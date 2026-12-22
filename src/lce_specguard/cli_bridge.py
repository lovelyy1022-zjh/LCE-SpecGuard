# -*- coding: utf-8 -*-
"""嘉立创EDA专业版 CLI 桥接层。

职责单一：把 `lceda-pro` 命令行封装成可复用的 Python 对象，不掺杂任何业务语义。

红线
    本模块只负责「发命令 / 解析 JSON 信封 / 管会话」，**不直接读写任何 .eprj3 工程文件**。
    所有工程数据必须经 `invoke` 进入编辑器 API 取得。
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# ------------------------------------------------------------------ 常量

def _default_cli() -> Path:
    """CLI 可执行文件解析：环境变量 LCE_LCEDA_EXE > PATH 中的 lceda-pro。
    其它机器请设 LCE_LCEDA_EXE 或把嘉立创EDA专业版加入 PATH（见 README 快速开始）。"""
    env = os.environ.get("LCE_LCEDA_EXE")
    if env:
        return Path(env)
    import shutil
    found = shutil.which("lceda-pro")
    if found:
        return Path(found)
    return Path("lceda-pro")


DEFAULT_CLI = _default_cli()
DEFAULT_PROJECTS_ROOT = Path(os.path.expanduser(r"~\Documents\LCEDA-Pro\projects"))
DEFAULT_TMP = Path(__file__).resolve().parent.parent.parent / "tmp" / "lce_specguard"


# ------------------------------------------------------------------ 异常

class CliError(RuntimeError):
    """CLI 信封返回 ok:false，或 invoke 内部的业务代码显式抛错。"""

    def __init__(self, message: str, *, code: str | None = None,
                 cause: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.cause = cause or {}


class ProjectNotReadyError(CliError):
    """工程 open 之后迟迟未就绪（getCurrentProjectInfo 持续 undefined）。"""


class BusinessError(CliError):
    """invoke 跑通了，但 JS 内部判定业务失败（Source API 返回 ok:false）。"""


# ------------------------------------------------------------------ 会话

@dataclass
class Session:
    """一次无头编辑器会话。"""

    session_id: str
    project_path: str
    headless: bool = True

    def __str__(self) -> str:  # pragma: no cover - 仅用于日志
        return f"<Session {self.session_id} {self.project_path}>"


# ------------------------------------------------------------------ 主体

class LcedaCli:
    """`lceda-pro` 命令行的最小封装。

    只做三件事：发命令、解析 JSON 信封、管理会话生命周期。
    业务能力（读原理图、改 PCB……）在 `toolkit` 层，不在这里。
    """

    def __init__(self, exe: Path | str = DEFAULT_CLI,
                 tmp: Path | str = DEFAULT_TMP,
                 projects_root: Path | str = DEFAULT_PROJECTS_ROOT) -> None:
        self.exe = Path(exe)
        self.tmp = Path(tmp)
        self.projects_root = Path(projects_root)
        self.tmp.mkdir(parents=True, exist_ok=True)

    # -- 底层 ------------------------------------------------------
    def run(self, args: list[str], timeout: int = 300) -> dict:
        """执行一条子命令，返回解析后的 JSON 信封。

        Raises:
            CliError: 无输出、输出非 JSON、或进程超时。
        """
        if not self.exe.exists():
            raise CliError(f"CLI 不存在: {self.exe}")
        try:
            proc = subprocess.run(
                [str(self.exe), *args], capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout,
            )
        except subprocess.TimeoutExpired as exc:
            raise CliError(f"CLI 超时({timeout}s): {' '.join(args[:3])}") from exc

        raw = (proc.stdout or "").strip()
        if not raw:
            raise CliError(
                f"CLI 无输出 (rc={proc.returncode}): {' '.join(args[:3])}\n"
                f"stderr: {(proc.stderr or '').strip()[:400]}"
            )
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise CliError(f"CLI 输出非 JSON: {raw[:400]}") from exc

    # -- 探活 ------------------------------------------------------
    def doctor(self) -> dict:
        """桥接连通性。返回 `{endpoint, connected, bridgeVersion, versionMatch}`。"""
        env = self.run(["doctor"])
        if not env.get("ok"):
            raise CliError(f"doctor 失败: {env.get('error')}")
        return env["value"]

    def mode(self) -> str:
        """运行模式：ONLINE / HALF_OFFLINE / OFFLINE。"""
        return self.run(["mode", "query"]).get("value", {}).get("mode", "UNKNOWN")

    def editor_version(self) -> str | None:
        """编辑器运行时版本（需要已有会话）。"""
        return None  # 由 toolkit 经 invoke 读取，CLI 层不越界

    # -- 会话 ------------------------------------------------------
    def open(self, project_path: Path | str, headless: bool = True) -> Session:
        """打开一个无头会话。"""
        path = Path(project_path)
        if not path.exists():
            raise CliError(f"工程不存在: {path}")
        env = self.run(
            ["open", "--path", str(path).replace("\\", "/"),
             "--headless", "true" if headless else "false"],
            timeout=300,
        )
        if not env.get("ok"):
            raise CliError(f"open 失败: {env.get('error')}")
        value = env["value"]
        return Session(
            session_id=value["sessionId"],
            project_path=value.get("path") or str(path),
            headless=bool(value.get("headless", headless)),
        )

    def open_project(self, project_name: str, headless: bool = True) -> Session:
        """按工程名打开（约定：`<root>/<name>/<name>.eprj3`）。"""
        path = self.projects_root / project_name / f"{project_name}.eprj3"
        return self.open(path, headless=headless)

    def open_blank(self, headless: bool = True) -> Session:
        """打开一个**空白**编辑器会话（不加载任何工程）。

        任务书 06 整改 P0 要求"仅用新建空白无头会话，勿打开已有 sandbox_demo
        或注册工程"。CLI 的 `open` 不带 `--path` 即为裸编辑器窗口。
        """
        env = self.run(["open", "--headless", "true" if headless else "false"],
                       timeout=300)
        if not env.get("ok"):
            raise CliError(f"open(blank) 失败: {env.get('error')}")
        value = env["value"]
        return Session(
            session_id=value["sessionId"],
            project_path=value.get("path") or "",
            headless=bool(value.get("headless", headless)),
        )

    def close(self, session: Session | str) -> dict:
        """关闭会话并销毁窗口。"""
        sid = session.session_id if isinstance(session, Session) else session
        return self.run(["session", "close", "--session", sid, "--destroy"], timeout=120)

    def list_sessions(self) -> list[dict]:
        env = self.run(["session", "list"])
        return env.get("value", []) if env.get("ok") else []

    # -- invoke ----------------------------------------------------
    def invoke(self, session: Session | str, name: str, code: str,
               args: dict | None = None, timeout_ms: int = 180_000) -> Any:
        """执行一段**异步函数体**，返回信封里的 `value`。

        注意：invoke 的顶层 `ok:true` 只代表 JS 跑完了。真正的业务成败由 JS 内部
        显式 `throw` 决定——所有 JS 片段都以 `must()` 包裹 Source 调用，业务失败会抛错。

        Raises:
            BusinessError: JS 内部抛错（EXECUTION_ERROR 等）。
            CliError: CLI 层失败。
        """
        sid = session.session_id if isinstance(session, Session) else session
        code_file = self.tmp / f"{name}.js"
        code_file.write_text(code, encoding="utf-8")
        cmd = [
            "invoke", "--session", sid,
            "--code-file", str(code_file).replace("\\", "/"),
            "--ext-uuid", "eda",
            "--timeout", str(timeout_ms),
        ]
        if args is not None:
            cmd += ["--args", json.dumps(args, ensure_ascii=False)]

        env = self.run(cmd, timeout=timeout_ms // 1000 + 120)
        if not env.get("ok"):
            err = env.get("error", {}) or {}
            msg = f"{name} 调用失败: {err.get('code')} - {err.get('message')}"
            if err.get("code") == "EXECUTION_ERROR":
                raise BusinessError(msg, code=err.get("code"), cause=err.get("cause"))
            raise CliError(msg, code=err.get("code"), cause=err.get("cause"))
        return env.get("value")


# ------------------------------------------------------------------ 便捷函数

def connect(exe: Path | str = DEFAULT_CLI) -> LcedaCli:
    """建立桥接并做一次 doctor 探活。"""
    cli = LcedaCli(exe=exe)
    info = cli.doctor()
    if not info.get("connected"):
        raise CliError(f"编辑器未运行或桥接未连通: {info}")
    return cli
