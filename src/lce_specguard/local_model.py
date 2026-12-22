# -*- coding: utf-8 -*-
"""本机模型客户端（任务书 06 §3.3）。

硬约束
    - 只允许 ``http://127.0.0.1`` 直连，拒绝任何非本机地址，避免误调外部推理；
    - 串行请求，无并发；
    - 每次请求/响应原样落盘（请求体、响应体、耗时、模型名、参数），供验收复核；
    - 不读 ``.env``、不读密钥、不写共享服务配置；
    - 运行前核对 ``/api/tags`` 的 digest，与任务书给定值不符即报错，不静默继续。

支持的调用面
    Ollama 原生 ``POST /api/chat``（``stream: false``）。这是本机唯一实际使用的
    调用层，报告里明确标注「实际调用层 = Ollama /api/chat，非 MCP」。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

#: 任务书 06 §3.3 给定的模型身份
EXPECTED_MODEL = "qwen3:1.7b"
EXPECTED_DIGEST = "8f68893c685c3ddff2aa3fffce2aa60a30bb2da65ca488b61fff134a4d1730e7"

#: 只允许本机回环地址
_ALLOWED_HOSTS = ("127.0.0.1", "localhost", "::1")


class LocalModelError(RuntimeError):
    """本机模型不可用、身份不符或返回异常。"""


class NotLocalEndpoint(LocalModelError):
    """目标地址不是本机回环地址——拒绝调用（防外部推理）。"""


def _assert_local(base_url: str) -> str:
    from urllib.parse import urlparse
    u = urlparse(base_url)
    host = (u.hostname or "").lower()
    if u.scheme not in ("http", "https"):
        raise NotLocalEndpoint(f"仅支持 http(s)，收到 {u.scheme!r}")
    if host not in _ALLOWED_HOSTS:
        raise NotLocalEndpoint(
            f"拒绝调用非本机地址 {host!r}；任务书 06 禁止外部推理，"
            f"仅允许 {list(_ALLOWED_HOSTS)}")
    return base_url.rstrip("/")


class OllamaClient:
    """最小 Ollama 客户端，带完整轨迹落盘。"""

    def __init__(self, base_url: str = "http://127.0.0.1:11439",
                 model: str = EXPECTED_MODEL,
                 trace_dir: Path | str | None = None,
                 timeout: int = 180) -> None:
        self.base_url = _assert_local(base_url)
        self.model = model
        self.timeout = timeout
        self.trace_dir = Path(trace_dir) if trace_dir else None
        if self.trace_dir:
            self.trace_dir.mkdir(parents=True, exist_ok=True)
        self.calls: list[dict] = []

    # ------------------------------------------------------------ 探活
    def tags(self) -> list[dict]:
        url = f"{self.base_url}/api/tags"
        try:
            with urllib.request.urlopen(url, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.URLError as exc:
            raise LocalModelError(f"无法连接本机模型服务 {self.base_url}: {exc}") from exc
        return list(data.get("models") or [])

    def verify_identity(self) -> dict:
        """核对模型存在且 digest 与任务书一致。"""
        models = self.tags()
        hit = next((m for m in models if m.get("name") == self.model
                    or m.get("model") == self.model), None)
        if hit is None:
            raise LocalModelError(
                f"本机未安装 {self.model}；已发现: {[m.get('name') for m in models]}")
        digest = str(hit.get("digest") or "")
        if digest != EXPECTED_DIGEST:
            raise LocalModelError(
                f"{self.model} digest 不符：期望 {EXPECTED_DIGEST} 实际 {digest}；"
                f"不静默继续（任务书 06 §3.3 要求运行前核对）")
        return {"model": self.model, "digest": digest,
                "size": hit.get("size"), "name": hit.get("name"),
                "identityVerified": True}

    # ------------------------------------------------------------ 对话
    def chat(self, messages: list[dict], *, label: str = "call",
             options: dict | None = None, response_format: str | None = None,
             think: bool = False) -> dict:
        """发一次 /api/chat（非流式），返回 ``{content, raw, elapsedMs, ...}``。

        ``think=False``：qwen3 系默认开启思维链，会先输出大段 ``thinking`` 再给正文，
        实测单轮 80s+ 且经常把 ``num_predict`` 预算烧在思考上。本轮任务只关心
        「结构化动作决策」，故显式关闭思维链（Ollama 支持 ``think`` 字段）。
        """
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "options": options or {"temperature": 0, "num_predict": 700},
        }
        if not think:
            body["think"] = False
        if response_format:
            body["format"] = response_format

        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            f"{self.base_url}/api/chat", data=payload,
            headers={"Content-Type": "application/json"})

        started = time.time()
        record: dict[str, Any] = {"label": label, "model": self.model,
                                  "requestedAt": started, "request": body}
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw_text = resp.read().decode("utf-8", errors="replace")
            elapsed_ms = int((time.time() - started) * 1000)
            data = json.loads(raw_text)
            content = ((data.get("message") or {}).get("content") or "")
            record.update({
                "elapsedMs": elapsed_ms,
                "response": data,
                "content": content,
                "ok": True,
                "evalCount": data.get("eval_count"),
                "promptEvalCount": data.get("prompt_eval_count"),
                "totalDurationMs": (data.get("total_duration") or 0) // 1_000_000,
            })
        except urllib.error.URLError as exc:
            elapsed_ms = int((time.time() - started) * 1000)
            record.update({"elapsedMs": elapsed_ms, "ok": False,
                           "error": f"{type(exc).__name__}: {exc}"})
            self._save(record, label)
            self.calls.append(record)
            raise LocalModelError(f"模型请求失败({label}): {exc}") from exc
        except json.JSONDecodeError as exc:
            elapsed_ms = int((time.time() - started) * 1000)
            record.update({"elapsedMs": elapsed_ms, "ok": False,
                           "error": f"响应非 JSON: {exc}", "rawText": raw_text[:4000]})
            self._save(record, label)
            self.calls.append(record)
            raise LocalModelError(f"模型响应非 JSON({label}): {exc}") from exc

        self._save(record, label)
        self.calls.append(record)
        return record

    # ------------------------------------------------------------ 落盘
    def _save(self, record: dict, label: str) -> None:
        if not self.trace_dir:
            return
        safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in str(label))[:80]
        idx = len(self.calls) + 1
        path = self.trace_dir / f"{idx:03d}_{safe}.json"
        try:
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2, default=str),
                            encoding="utf-8")
        except Exception:  # noqa: BLE001 - 轨迹落盘失败不应中断推理
            pass

    # ------------------------------------------------------------ 汇总
    def summary(self) -> dict:
        ok = [c for c in self.calls if c.get("ok")]
        return {
            "baseUrl": self.base_url,
            "model": self.model,
            "callCount": len(self.calls),
            "okCount": len(ok),
            "failedCount": len(self.calls) - len(ok),
            "totalElapsedMs": sum(int(c.get("elapsedMs") or 0) for c in self.calls),
            "calls": [{"label": c.get("label"), "ok": c.get("ok"),
                       "elapsedMs": c.get("elapsedMs"),
                       "evalCount": c.get("evalCount"),
                       "error": c.get("error")} for c in self.calls],
        }
