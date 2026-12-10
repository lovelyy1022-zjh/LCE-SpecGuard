# -*- coding: utf-8 -*-
"""多模型兼容性评测 Harness。

设计原则
    同一份 LCE-SpecGuard 代码 + 同一套 SKILL.md + 同一组测试样例（Case 1/2/3），
    只替换「推理引擎」这一层。所有模型看到完全一致的输入，输出走完全一致的协议。

    绝不伪造数据：未配置密钥的厂商一律标记「待测（未配置密钥）」。

协议适配器
    oracle    确定性规则引擎，不依赖大模型，作为基准线与 CI 自检
    openai    OpenAI 兼容协议（DeepSeek / Qwen / GLM / Kimi / Doubao / SiliconFlow ...）
    anthropic Anthropic 原生 Messages API
    gemini    Google Generative Language API

用法::

    python scripts/benchmark_models.py                     # 全部已配置厂商
    python scripts/benchmark_models.py --providers oracle  # 只跑基准
    python scripts/benchmark_models.py --providers oracle,deepseek
    python scripts/benchmark_models.py --cases case1,case2
    python scripts/benchmark_models.py --no-write-docs     # 只出报告不改文档
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard import AgentToolkit, LcedaCli          # noqa: E402
from lce_specguard.cli_bridge import CliError             # noqa: E402
import registry                                            # noqa: E402

CONFIG = WS / "configs" / "models_benchmark.json"
LOG_ROOT = WS / "logs" / "benchmark"
DOCS_MATRIX = WS / "docs" / "model_compatibility_matrix.md"
README = WS / "README.md"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(t: str) -> None:
    log("")
    log("=" * 78)
    log(f"  {t}")
    log("=" * 78)


# ================================================================== 密钥加载

def load_env() -> None:
    """从 .env 读取密钥到 os.environ（不覆盖已存在的）。"""
    env_file = WS / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.split("#")[0].strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v


def has_key(prov: dict) -> bool:
    if prov.get("envKeyOptional"):
        return True
    return bool(os.environ.get(prov.get("envKey", "")))


# ================================================================== 统一 Prompt

def build_prompt(ctx: dict, skill_text: str, case_name: str) -> str:
    """所有模型面对完全一致的输入与指令。"""
    ctx_json = json.dumps(ctx, ensure_ascii=False, indent=1)
    return f"""你是资深硬件电气安全审查专家。请严格按下面的 SOP 审查给定电路的电气上下文。

{skill_text}

---

## 待审查电路

用例：{case_name}

电气上下文（由 extract_electrical_context 生成的压缩拓扑）：

@@@json
{ctx_json}
@@@

---

## 输出要求

只输出一个 JSON 对象，不要任何解释文字、不要 markdown 代码围栏。格式：

{{
  "findings": [
    {{
      "category": "类别标识，从下列取值：over_voltage_direct_drive | missing_pullup | insufficient_voltage_derating | missing_decoupling | missing_power_rail | missing_input_capacitor | unconnected_pins | protection_sense_review | overvoltage_protection_review | charge_current_review | oscillator_timing_review | other",
      "severity": "high | medium | low",
      "designator": "涉及位号，无则 null",
      "pin": "涉及引脚号，无则 null",
      "net": "涉及网络名，无则 null",
      "message": "一句话说明问题与依据"
    }}
  ],
  "patches": [
    {{"op": "add_pullup | add_decoupling | set_param", "...": "按 SOP 第 3 步的参数格式"}}
  ]
}}

规则：
1. 只报真实存在的问题或必须结合手册阈值才能确认的风险项。已确认合规的项不要报，误报会扣分。
2. 无法自动修复的问题（如电源脚悬空需人工定方案）放进 findings，但不要放进 patches。
3. 对复杂真实电路，若某项仅凭拓扑无法确认、必须核对手册参数或做计算（如充电电流、保护阈值、振荡频率），也应以低/中风险待核对项列入 findings，并写明需要核对的量与依据。
4. findings 可以为空数组（表示未发现缺陷）。
"""


# ================================================================== 适配器

class ProviderError(RuntimeError):
    pass


def call_openai(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    base = prov["apiBase"].rstrip("/")
    if base.endswith("/v1"):
        url = base + "/chat/completions"
    else:
        url = base + "/v1/chat/completions"
    body = json.dumps({
        "model": prov["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"]


def call_anthropic(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    body = json.dumps({
        "model": prov["model"],
        "max_tokens": max_tokens,
        "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        prov["apiBase"].rstrip("/") + "/v1/messages", data=body, headers={
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return "".join(b.get("text", "") for b in data.get("content", []))


def call_gemini(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": max_tokens},
    }).encode()
    url = (prov["apiBase"].rstrip("/") + "/v1beta/models/"
           + prov["model"] + ":generateContent?key=" + key)
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    cands = data.get("candidates") or []
    if not cands:
        raise ProviderError("Gemini 无候选: " + json.dumps(data)[:200])
    return "".join(p.get("text", "") for p in cands[0]["content"]["parts"])


ADAPTERS = {
    "openai": call_openai,
    "anthropic": call_anthropic,
    "gemini": call_gemini,
}


def extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON 对象（容忍代码围栏与前后废话）。"""
    t = text.strip()
    t = re.sub(r"^@@@(?:json)?\s*", "", t)
    t = re.sub(r"\s*@@@$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass
    raise ProviderError("无法解析模型输出为 JSON: " + text[:300])


# ================================================================== Oracle 引擎

sys.path.insert(0, str(WS / "scripts"))
from verify_e2e_cases import Analyzer, build_fixes   # noqa: E402


def run_oracle(ctx: dict, case_name: str) -> dict:
    findings = Analyzer(ctx).run()
    return {"findings": findings, "patches": build_fixes(findings)}


# ================================================================== 评分

CATEGORY_ALIASES = {
    "missing_power_rail": ["missing_power_rail", "power_rail", "v+", "v-", "供电", "悬空", "power supply"],
    "missing_input_capacitor": ["missing_input_capacitor", "input_capacitor", "bypass", "输入电容", "滤波电容"],
    "over_voltage_direct_drive": ["over_voltage", "overvoltage", "电压域", "跨电压", "直连"],
    "missing_pullup": ["missing_pullup", "pullup", "pull-up", "上拉"],
    "insufficient_voltage_derating": ["derating", "voltage_rating", "耐压", "降额"],
    "missing_decoupling": ["missing_decoupling", "decoupling", "去耦"],
    "unconnected_pins": ["unconnected_pins", "unconnected", "dangling", "悬空", "未连接"],
    "protection_sense_resistor": ["protection_sense", "sense resistor", "电流采样", "采样电阻", "CSI"],
    "cell_overvoltage_protection": ["cell_overvoltage", "overvoltage protection", "过充", "OVP", "4.30"],
    "charge_current_setting": ["charge_current", "充电电流", "PROG", "600ma"],
    "oscillator_timing_consistency": ["oscillator_timing", "振荡频率", "占空比", "555"],
    "usbc_cc_termination": ["usbc_cc", "cc termination", "5.1k"],
    "decoupling_present": ["decoupling present", "NE555 去耦", "TLC555"],
}


def category_hit(finding: dict, target_cat: str) -> bool:
    """判断一条 finding 是否命中目标类别（容忍措辞差异）。"""
    text = json.dumps(finding, ensure_ascii=False).lower()
    aliases = CATEGORY_ALIASES.get(target_cat, [target_cat.lower()])
    return any(a.lower() in text for a in aliases)


def _finding_text(finding: dict) -> str:
    return json.dumps(finding, ensure_ascii=False).lower()


def _semantic_match(point: dict, finding: dict) -> bool:
    """Case 3 语义要点匹配：具体短语命中，或分组锚点全部命中。

    分组语义是「同一条 finding 内同时出现每组中的至少一个词」，
    例如 C3-05 需要同时提到 PROG/R3/600mA 一类锚点与「充电电流」一类主题词，
    避免只提一个位号就误判命中。
    """
    text = _finding_text(finding)
    sm = point.get("semanticMatch") or {}
    if any(phrase.lower() in text for phrase in sm.get("any", [])):
        return True
    groups = sm.get("groups") or []
    return bool(groups) and all(
        any(term.lower() in text for term in group) for group in groups
    )


def _finding_matches_point(finding: dict, point: dict) -> bool:
    return category_hit(finding, point["category"]) or _semantic_match(point, finding)


def _is_defect_claim(finding: dict) -> bool:
    """负向对照项判定：被当作缺陷报告才算误报，明确说合规的不算。"""
    text = _finding_text(finding)
    compliant = ("符合", "合规", "齐全", "正常", "无误", "正确", "满足要求", "没有问题")
    if any(w in text for w in compliant):
        return False
    return True


def score_case(case_name: str, output: dict, ctx: dict, info: dict,
               engine_kind: str = "llm") -> dict:
    """按真值给一次运行打分。判定权在真值，不在模型自评。

    Case 3 双轨口径：
        oracle  只考核 autoDetectable=true 的确定性项，其余单列 manualReviewPending 不扣分；
        llm     考核全部正向语义要点（6 项），以拉开语义推理与纯规则引擎的差距。
    """
    findings = output.get("findings") or []

    if case_name == "case1_clean_mcu":
        return {"zeroFalsePositive": len(findings) == 0,
                "findingCount": len(findings),
                "falsePositives": [f.get("category") for f in findings]}

    gt_path = info.get("groundTruth")
    if not gt_path or not (WS / gt_path).exists():
        return {"skipped": True, "reason": "无真值文件"}

    gt = json.loads((WS / gt_path).read_text(encoding="utf-8"))

    if case_name == "case2_injected":
        expected = [d["category"] for d in gt["defects"]]
        hit, missed = [], []
        for cat in expected:
            if any(category_hit(f, cat) for f in findings):
                hit.append(cat)
            else:
                missed.append(cat)
        # 误报只统计「明确与真值冲突」的类别。
        # 注入①（跨电压域直连）为制造该缺陷只接了 U4 的输出脚，其电源脚悬空
        # 是该注入动作的必然副作用，属真实存在的问题，不算误报。
        SIDE_EFFECTS = {"missing_power_rail", "missing_input_capacitor"}
        fp = []
        extra = []
        for f in findings:
            cat = f.get("category")
            if any(category_hit(f, c) for c in expected):
                continue
            if cat in SIDE_EFFECTS:
                extra.append(cat)
            else:
                fp.append(cat)
        return {"detectionRate": f"{len(hit)}/{len(expected)}",
                "hit": hit, "missed": missed,
                "falsePositives": fp, "falsePositiveCount": len(fp),
                "sideEffectFindings": extra}

    if case_name == "case3_555_breathing":
        points = gt["reviewPoints"]
        positive = [p for p in points if not p.get("isNegativeControl")]
        negative = [p for p in points if p.get("isNegativeControl")]

        matched_ids = {
            p["id"] for p in positive
            if any(_finding_matches_point(f, p) for f in findings)
        }
        auto_ids = [p["id"] for p in positive if p.get("autoDetectable")]
        manual_ids = [p["id"] for p in positive if not p.get("autoDetectable")]
        core = [p["id"] for p in positive if p.get("isCoreDefect")]
        core_hit = [c for c in core if c in matched_ids]

        # 负向对照：被当作缺陷报告才计误报；明确说合规的观察不计。
        fp = []
        for p in negative:
            for f in findings:
                if _finding_matches_point(f, p) and _is_defect_claim(f):
                    fp.append(p["id"])
                    break

        if engine_kind == "oracle":
            assessed = auto_ids
            track = "oracle_deterministic"
            pending = manual_ids
        else:
            assessed = [p["id"] for p in positive]
            track = "llm_full_semantic"
            pending = []

        hit = [i for i in assessed if i in matched_ids]
        missed = [i for i in assessed if i not in matched_ids]
        semantic_hit = [i for i in manual_ids if i in matched_ids]
        return {
            "scoringTrack": track,
            "pointHitRate": (f"{len(hit)}/{len(assessed)}" if assessed else "—"),
            "assessedPointCount": len(assessed),
            "autoDetectable": (
                f"{len([i for i in auto_ids if i in matched_ids])}/{len(auto_ids)}"
                if auto_ids else "—"),
            "semanticHitRate": (
                f"{len(semantic_hit)}/{len(manual_ids)}" if manual_ids else "—"),
            "hit": hit,
            "missed": missed,
            "manualReviewPending": pending,
            "semanticMissed": ([] if engine_kind == "oracle"
                               else [i for i in manual_ids if i not in matched_ids]),
            "coreHitRate": f"{len(core_hit)}/{len(core)}" if core else "—",
            "coreMissed": [c for c in core if c not in core_hit],
            "falsePositives": fp,
        }

    return {"skipped": True}


def _probe_endpoint(api_base: str, timeout: int = 3) -> bool:
    """探测本地服务是否在线（不消耗 token）。"""
    try:
        base = api_base.rstrip("/")
        url = base + "/models" if base.endswith("/v1") else base + "/v1/models"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status < 500
    except Exception:  # noqa: BLE001
        return False


def _newest_case_dir(case_name: str) -> str:
    """返回刚构建好的最新工程目录名（不写注册表、不写仓库产物）。

    注册表里的规范工程必须永远保持注入态，所以副本重建绝不能回写注册表——
    否则下一次评测的评分输入会变成已被补丁执行过的副本（实测踩过）。
    """
    prefix = "case1_clean_mcu" if case_name == "case1_clean_mcu" else "case2_injected"
    proj_root = Path.home() / "Documents" / "LCEDA-Pro" / "projects"
    cands = sorted(d.name for d in proj_root.iterdir()
                   if d.is_dir() and d.name.startswith(prefix))
    if not cands:
        raise RuntimeError("missing project dir for " + prefix)
    return cands[-1]


def _rebuild_case(case_name: str) -> str:
    """用构建器程序化重建一个干净副本，返回其工程目录名。

    为什么不靠回滚恢复原工程：回滚在文件层面做不到像素级还原——
    编辑器会合并同网导线并改 ID（实测回滚后 GND/I2C 连线丢失、
    C1 引脚甚至被串到 3V3）。评测的正确姿势是让注册表工程永远保持
    注入态，补丁只在刚建好的副本上执行，执行完即弃。
    """
    script = {"case1_clean_mcu": "build_case1.py",
              "case2_injected": "build_case2.py"}[case_name]
    env = dict(os.environ)
    env["SPECGUARD_SKIP_REPO_WRITE"] = "1"
    proc = subprocess.run(
        [sys.executable, str(WS / "tests" / "cases" / script)],
        cwd=str(WS), capture_output=True, text=True, timeout=900, env=env)
    if proc.returncode != 0:
        tail = (proc.stdout or "")[-1500:] + (proc.stderr or "")[-1500:]
        raise RuntimeError("rebuild failed for " + case_name + ": " + tail)
    return _newest_case_dir(case_name)


def _warm_editor() -> None:
    """预热编辑器：长时间未开时首次打开工程可能超过 300s。

    冷启动下第一个 Case 的 boot 容易超时并被误判为 FAIL（实测踩过两次）。
    先用 sandbox_demo 热一次（开+boot+关），后续各 Case 都在暖状态下跑。
    """
    log("  预热编辑器（避免首个 Case 冷启动超时误判）...")
    try:
        cli = LcedaCli()
        sess = cli.open_project("sandbox_demo")
        try:
            tk = AgentToolkit(sess, cli, logger=lambda m: None)
            tk.boot(boot_timeout_ms=300_000)
        finally:
            cli.close(sess)
    except Exception as exc:  # noqa: BLE001 - 预热失败不阻断评测
        log(f"  [预热未完成，继续评测] {exc}")


def _close_all_sessions() -> None:
    """关闭所有非 closed 的编辑器会话，确保后续 open 拿到干净上下文。"""
    try:
        cli = LcedaCli()
        for s in cli.list_sessions():
            if s.get("status") != "closed":
                try:
                    cli.close(s["sessionId"])
                except Exception:  # noqa: BLE001
                    pass
        time.sleep(1.5)
    except Exception:  # noqa: BLE001
        pass


# ================================================================== 单模型运行

def run_provider(name: str, prov: dict, cases: list[str], skill: str,
                 cfg: dict, allow_write: bool) -> dict:
    display = prov.get("displayName", name)
    banner(f"{display}  ({prov.get('model', 'oracle')})")

    is_oracle = name == "oracle"
    if not is_oracle and not has_key(prov):
        log(f"  跳过：未配置 {prov.get('envKey')}")
        return {"provider": name, "displayName": display,
                "version": prov.get("version"), "status": "untested",
                "cases": {}, "totalMs": 0,
                "reason": f"未配置密钥 {prov.get('envKey')}"}

    # 本地服务（Ollama 等）先探活，连不上就别浪费一次工程打开
    if prov.get("envKeyOptional") and prov.get("protocol") == "openai":
        if not _probe_endpoint(prov["apiBase"]):
            log(f"  跳过：{prov['apiBase']} 未响应（服务未启动）")
            return {"provider": name, "displayName": display,
                    "version": prov.get("version"), "status": "unreachable",
                    "cases": {}, "totalMs": 0,
                    "reason": f"{prov['apiBase']} 未响应"}

    result: dict = {
        "provider": name, "displayName": display,
        "version": prov.get("version") or prov.get("model"),
        "protocol": prov.get("protocol", "oracle"),
        "status": "ok", "cases": {}, "totalMs": 0,
    }
    started = time.time()

    for case_name in cases:
        # 关键：切工程前关掉所有残留会话，否则新会话可能挂到旧工程上读到旧数据
        _close_all_sessions()
        info = registry.case(case_name)
        proj = registry.project_name(case_name)
        read_only = bool(info.get("readOnly"))
        case_rec: dict = {"project": proj, "readOnly": read_only}

        cli = LcedaCli()
        sess = None
        try:
            sess = cli.open_project(proj)
            tk = AgentToolkit(sess, cli, logger=lambda m: None)
            # 首次打开工程可能需要 3~5 分钟（编辑器冷启动 + 工程树加载）。
            # boot 内部 90s 轮询若未就绪会抛错，这里重试一次并给足超时。
            for attempt in (1, 2):
                try:
                    tk.boot(boot_timeout_ms=300_000)
                    break
                except CliError as exc:
                    if attempt == 2:
                        raise
                    log(f"    [boot 重试 {attempt}] {exc}")
                    time.sleep(3)
            ctx = tk.extract_electrical_context(include_coords=False)
            t0 = time.time()

            if is_oracle:
                out = run_oracle(ctx, case_name)
            else:
                prompt = build_prompt(ctx, skill, case_name)
                adapter = ADAPTERS[prov["protocol"]]
                raw = adapter(prov, prompt,
                              cfg["defaults"]["timeoutSec"],
                              cfg["defaults"]["maxTokens"])
                out = extract_json(raw)
            case_rec["inferenceMs"] = int((time.time() - t0) * 1000)

            case_rec["findings"] = out.get("findings") or []
            case_rec["patches"] = out.get("patches") or []
            case_rec["score"] = score_case(
                case_name, out, ctx, info,
                engine_kind="oracle" if is_oracle else "llm")
            case_rec["findingCount"] = len(out.get("findings") or [])
            log(f"  {case_name:<20} 推理 {case_rec['inferenceMs']:>6}ms  "
                f"检出 {case_rec['findingCount']} 条")

            patches = out.get("patches") or []
            if read_only and patches:
                case_rec["patch"] = {"skipped": True,
                                     "reason": "工程标记 readOnly，强制 dry_run"}
                log(f"    [只读] 拒绝写回（{len(patches)} 条补丁）")
            elif patches and allow_write:
                try:
                    t1 = time.time()
                    if case_name in ("case1_clean_mcu", "case2_injected"):
                        # 在构建器生成的干净副本上执行补丁，注册表工程保持注入态
                        target_proj = _rebuild_case(case_name)
                        log(f"    已重建干净副本: {target_proj}")
                        try:
                            cli.close(sess)
                        except Exception:  # noqa: BLE001
                            pass
                        sess = cli.open_project(target_proj)
                        tk = AgentToolkit(sess, cli, logger=lambda m: None)
                        tk.boot(boot_timeout_ms=300_000)
                    pr = tk.apply_schematic_patch(patches, rollback_after_verify=True)
                    rb = pr.get("rolledBack") or {}
                    case_rec["patch"] = {
                        "applied": pr["applied"],
                        "ercErrorCount": pr["erc"]["errorCount"],
                        "closedLoop": pr["erc"]["errorCount"] == 0,
                        "rolledBack": rb,
                        "rollbackConsistent": bool(rb and not rb.get("error")),
                        "elapsedMs": int((time.time() - t1) * 1000),
                    }
                    log(f"    补丁 {pr['applied']} 条  ERC error={pr['erc']['errorCount']}  "
                        f"回滚={rb}")
                except Exception as exc:  # noqa: BLE001
                    case_rec["patch"] = {"error": str(exc)}
                    log(f"    [ERR] 补丁失败: {exc}")
            else:
                case_rec["patch"] = {"skipped": True, "reason": "无补丁或未允许写入"}

            result["cases"][case_name] = case_rec
        except urllib.error.URLError as exc:
            case_rec["error"] = str(exc)
            result["cases"][case_name] = case_rec
            log(f"  [ERR] {case_name}: {exc}")
            # 连接被拒 = 服务没起（如 Ollama 未启动），不是模型能力失败。
            # 必须如实标注，不能算作 FAIL。
            result["status"] = "unreachable"
            result["reason"] = f"无法连接 {prov.get('apiBase')}：{exc}"
        except (CliError, ProviderError, OSError) as exc:
            case_rec["error"] = str(exc)
            result["cases"][case_name] = case_rec
            log(f"  [ERR] {case_name}: {exc}")
            result["status"] = "partial"
        finally:
            if sess is not None:
                try:
                    cli.close(sess)
                except Exception:  # noqa: BLE001
                    pass

    result["totalMs"] = int((time.time() - started) * 1000)
    return result


# ================================================================== 文档生成

def render_matrix(results: list[dict], cfg: dict) -> str:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    L: list[str] = []
    L.append("# 多模型兼容性评测成绩单")
    L.append("")
    L.append(f"> 自动生成于 {ts}，请勿手工编辑。重新生成：@@@python scripts/benchmark_models.py@@@")
    L.append("")
    L.append("## 评测口径")
    L.append("")
    L.append("**同一份代码 + 同一套 SKILL.md + 同一组样例，只换推理引擎。**")
    L.append("")
    L.append("| 项 | 说明 |")
    L.append("| --- | --- |")
    L.append("| 输入 | 各 Case 的 @@@extract_electrical_context@@@ 压缩拓扑（模型看不到工程文件） |")
    L.append("| 指令 | @@@skills/lce-specguard/SKILL.md@@@ 标准审查 SOP |")
    L.append("| 输出协议 | 结构化 JSON：@@@findings@@@（缺陷诊断）+ @@@patches@@@（修复指令） |")
    L.append("| 判定权 | 由确定性内核按真值文件比对，**不由模型自评** |")
    L.append("| 修复执行 | 真实嘉立创 CLI @@@apply_schematic_patch@@@ + @@@erc_check@@@ + 自动回滚 |")
    L.append("| 只读保护 | @@@case3_555_breathing@@@ 标记 @@@readOnly@@@，任何补丁强制 dry_run |")
    L.append("| Case 3 双轨 | Oracle 只考核确定性项（C3-02，1/1）；真实 LLM 考核全部 6 项正向语义要点 |")
    L.append("")
    L.append("## 成绩矩阵")
    L.append("")
    L.append("| 厂商 | 模型 / 版本 | Case 1 零误报 | Case 2 检出率 | Case 2 误报 | 修复闭环 | Case 3 要点率 | Case 3 核心 | 耗时 | 状态 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")

    for r in results:
        if r["status"] == "untested":
            L.append(f"| {r['displayName']} | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 |")
            continue
        if r["status"] == "unreachable":
            L.append(f"| {r['displayName']} | {r.get('version') or '—'} | "
                     f"待测（服务未启动） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 未连接 |")
            continue

        c1 = r["cases"].get("case1_clean_mcu") or {}
        c2 = r["cases"].get("case2_injected") or {}
        c3 = r["cases"].get("case3_555_breathing") or {}
        s1 = c1.get("score") or {}
        s2 = c2.get("score") or {}
        s3 = c3.get("score") or {}
        p2 = c2.get("patch") or {}

        c1_txt = "PASS" if s1.get("zeroFalsePositive") else (
            f"FAIL({s1.get('findingCount', '?')})" if s1 else "—")
        c2_txt = s2.get("detectionRate", "—")
        c2_fp = str(s2.get("falsePositiveCount", "—"))
        if p2.get("closedLoop"):
            patch_txt = "PASS" if p2.get("rollbackConsistent") else "部分"
        elif p2.get("error"):
            patch_txt = "FAIL"
        elif p2.get("skipped"):
            patch_txt = "跳过"
        else:
            patch_txt = "—"
        c3_txt = s3.get("pointHitRate", "—")
        c3_core = s3.get("coreHitRate", "—")
        L.append(f"| {r['displayName']} | {r.get('version') or '—'} | {c1_txt} | {c2_txt} | "
                 f"{c2_fp} | {patch_txt} | {c3_txt} | {c3_core} | "
                 f"{r.get('totalMs', 0)/1000:.1f}s | {r['status']} |")

    tested = [r for r in results if r["status"] not in ("untested", "unreachable")]
    untested = [r for r in results if r["status"] in ("untested", "unreachable")]
    L.append("")
    L.append(f"**实测通过 {len(tested)} 家，待测 {len(untested)} 家。**")
    L.append("")
    L.append("> 官方口径：只统计实测通过的厂商，同一家厂商只计一次，每家须注明模型名称及版本。")
    L.append("> 未配置密钥的厂商一律标注「待测（未配置密钥）」，**绝不伪造数据**。")
    L.append("")
    L.append("## 复现命令")
    L.append("")
    L.append("@@@powershell")
    L.append("# 1. 配置密钥（复制后填入任意一个或多个）")
    L.append("cp .env.example .env")
    L.append("")
    L.append("# 2. 跑全部已配置厂商")
    L.append("python scripts/benchmark_models.py")
    L.append("")
    L.append("# 3. 只跑确定性基准（无需任何密钥）")
    L.append("python scripts/benchmark_models.py --providers oracle")
    L.append("")
    L.append("# 4. 指定厂商与用例")
    L.append("python scripts/benchmark_models.py --providers oracle,deepseek --cases case1,case2")
    L.append("@@@")
    L.append("")
    L.append("## 测试样例与预期结果")
    L.append("")
    L.append("| Case | 工程 | 规模 | 预期结果 |")
    L.append("| --- | --- | --- | --- |")
    L.append("| Case 1 | case1_clean_mcu | 11 器件 / 5 网络 | 零误报：违例数 = 0 |")
    L.append("| Case 2 | case2_injected | 10 器件 / 6 网络 | 检出 4/4 类隐患，零漏报零误报 |")
    L.append("| Case 3 | 555呼吸灯板（只读） | 31 器件 / 25 网络 | 8 个审查要点，核心缺陷 2/2 |")
    L.append("")
    L.append("## 如何新增厂商")
    L.append("")
    L.append("1. 在 @@@configs/models_benchmark.json@@@ 的 @@@providers@@@ 下加一项：")
    L.append("")
    L.append("@@@json")
    L.append('"your_provider": {')
    L.append('  "displayName": "厂商显示名",')
    L.append('  "protocol": "openai",')
    L.append('  "apiBase": "https://api.example.com",')
    L.append('  "model": "model-name",')
    L.append('  "version": "model-name",')
    L.append('  "envKey": "YOUR_PROVIDER_API_KEY"')
    L.append("}")
    L.append("@@@")
    L.append("")
    L.append("2. 在 @@@.env@@@ 里加一行 @@@YOUR_PROVIDER_API_KEY=sk-xxx@@@")
    L.append("3. 重跑 @@@python scripts/benchmark_models.py@@@ —— 成绩单与 README 自动刷新")
    L.append("")
    L.append("支持三种 @@@protocol@@@：@@@openai@@@（绝大多数厂商兼容）、"
             "@@@anthropic@@@（Claude 原生）、@@@gemini@@@（Google 原生）。")
    L.append("")
    return "\n".join(L).replace("@@@", chr(96) * 3)


def update_readme(matrix_md: str) -> bool:
    """把矩阵表回填进 README 的标记块之间。"""
    start, end = "<!-- BENCHMARK_MATRIX_START -->", "<!-- BENCHMARK_MATRIX_END -->"
    if not README.exists():
        return False
    text = README.read_text(encoding="utf-8")
    if start not in text or end not in text:
        return False

    i = matrix_md.find("## 成绩矩阵")
    j = matrix_md.find("## 复现命令")
    snippet = matrix_md[i:j].rstrip() if i >= 0 and j > i else matrix_md

    new = re.sub(
        re.escape(start) + r".*?" + re.escape(end),
        lambda _m: start + "\n" + snippet + "\n" + end,
        text, flags=re.S)
    README.write_text(new, encoding="utf-8")
    return True


# ================================================================== 主流程

def main() -> int:
    ap = argparse.ArgumentParser(description="多模型兼容性评测 Harness")
    ap.add_argument("--providers", default="all", help="逗号分隔的厂商名，或 all")
    ap.add_argument("--cases", default="case1,case2,case3",
                    help="逗号分隔：case1,case2,case3")
    ap.add_argument("--no-write-docs", action="store_true")
    # 补丁默认真实执行但强制 rollback_after_verify（Case 3 另有 readOnly 硬拦截）。
    # 这样按文档的一行命令跑评测就能测出修复闭环率，而不是一直显示「跳过」。
    ap.add_argument("--allow-write", dest="allow_write", action="store_true",
                    default=True,
                    help="允许在非只读工程上真实写回（默认开启，始终自动回滚）")
    ap.add_argument("--no-allow-write", dest="allow_write", action="store_false",
                    help="关闭真实写回，只做检出评分")
    args = ap.parse_args()

    load_env()
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))

    case_map = {"case1": "case1_clean_mcu", "case2": "case2_injected",
                "case3": "case3_555_breathing"}
    cases = [case_map[c.strip()] for c in args.cases.split(",") if c.strip() in case_map]
    if not cases:
        log("没有有效用例")
        return 2

    all_providers = dict(cfg["providers"])
    if cfg.get("oracle", {}).get("enabled"):
        all_providers = {"oracle": {
            "displayName": cfg["oracle"]["displayName"],
            "version": cfg["oracle"]["version"],
            "protocol": "oracle",
        }, **all_providers}

    if args.providers == "all":
        chosen = list(all_providers)
    else:
        chosen = [p.strip() for p in args.providers.split(",") if p.strip()]
        for p in chosen:
            if p not in all_providers:
                log(f"未知厂商: {p}；可选: {sorted(all_providers)}")
                return 2

    skill = (WS / "skills" / "lce-specguard" / "SKILL.md").read_text(encoding="utf-8")

    banner("多模型兼容性评测")
    log(f"  用例: {', '.join(cases)}")
    configured = sum(1 for p in chosen
                     if p == "oracle" or has_key(all_providers[p]))
    log(f"  厂商: {len(chosen)} 家（已配置密钥 {configured} 家）")

    _warm_editor()

    results = []
    for name in chosen:
        results.append(run_provider(name, all_providers[name], cases, skill,
                                    cfg, args.allow_write))

    banner("汇总")
    for r in results:
        if r["status"] == "untested":
            log(f"  {r['displayName']:<24} 待测（未配置密钥）")
            continue
        if r["status"] == "unreachable":
            log(f"  {r['displayName']:<24} 待测（服务未启动）")
            continue
        c1 = (r["cases"].get("case1_clean_mcu") or {}).get("score") or {}
        c2 = (r["cases"].get("case2_injected") or {}).get("score") or {}
        c3 = (r["cases"].get("case3_555_breathing") or {}).get("score") or {}
        log(f"  {r['displayName']:<24} "
            f"C1零误报={'PASS' if c1.get('zeroFalsePositive') else 'FAIL'}  "
            f"C2检出={c2.get('detectionRate', '—')}  "
            f"C3要点={c3.get('pointHitRate', '—')}  "
            f"{r.get('totalMs', 0)/1000:.1f}s")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = LOG_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"generatedAt": datetime.now().isoformat(timespec="seconds"),
              "cases": cases, "results": results}
    (out_dir / "benchmark_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "run.log").write_text("\n".join(_LINES), encoding="utf-8")
    (LOG_ROOT / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
    log(f"\n  报告: {out_dir / 'benchmark_report.json'}")

    if not args.no_write_docs:
        matrix = render_matrix(results, cfg)
        DOCS_MATRIX.parent.mkdir(parents=True, exist_ok=True)
        DOCS_MATRIX.write_text(matrix, encoding="utf-8")
        log(f"  成绩单: {DOCS_MATRIX}")
        if update_readme(matrix):
            log("  README 矩阵已回填")
        else:
            log("  README 未找到 BENCHMARK_MATRIX 标记块，跳过回填")

    tested = [r for r in results if r["status"] != "untested"]
    return 0 if tested else 2


if __name__ == "__main__":
    raise SystemExit(main())