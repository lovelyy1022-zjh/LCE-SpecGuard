"""真实已安装模式自检（05A）。

必须在源码树之外、PYTHONPATH 清空、且不依赖 repo `src` 的条件下运行：
  1. `python -I` 从 site-packages 导入 lce_specguard，打印导入路径、包内 JSON、工具 schema；
  2. 启动安装后的 console script `lce-specguard-mcp(.exe)`，完成 initialize + tools/list；
  3. 比较两者工具名与 20 工具契约，核对包内 manufacturer_evidence.json。
任何一项失败返回非 0。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

EXPECTED_TOOLS = 20


def clean_env() -> dict:
    env = dict(os.environ)
    for k in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(k, None)
    return env


def scratch_dir() -> Path:
    """Create a scratch cwd that inherits ACLs.

    ``tempfile.TemporaryDirectory`` creates its directory with mode ``0o700``,
    which this host sandbox denies to the very process that created it (the same
    effect documented in ``run_tests.py``); the denial then surfaces during
    cleanup as ``PermissionError`` and aborts the check.  ``os.makedirs``
    inherits the writable ACE, so the probe cwd is created that way and removed
    best-effort afterwards.  This changes only where the probe runs, not what it
    checks.
    """
    base = Path(tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    target = base / f"lce-installed-probe-{os.urandom(6).hex()}"
    os.makedirs(target, exist_ok=True)
    return target


def probe_installed() -> dict:
    code = r"""
import json, sys
import lce_specguard
from pathlib import Path
from importlib.metadata import version
from lce_specguard.mcp_server import SERVER_VERSION
base = Path(lce_specguard.__file__).resolve().parent
print(json.dumps({
    "file": str(Path(lce_specguard.__file__).resolve()),
    "version": getattr(lce_specguard, "__version__", None),
    "distVersion": version("lce-specguard"),
    "serverVersion": SERVER_VERSION,
    "evidenceJson": (base / "manufacturer_evidence.json").is_file(),
    "tools": [t["name"] for t in lce_specguard.TOOL_SCHEMAS],
    "sysPath": sys.path,
}, ensure_ascii=False))
"""
    cwd = scratch_dir()
    try:
        res = subprocess.run([sys.executable, "-I", "-c", code], cwd=str(cwd),
                             capture_output=True, text=True, encoding="utf-8",
                             env=clean_env(), timeout=120)
    finally:
        shutil.rmtree(cwd, ignore_errors=True)
    if res.returncode != 0:
        raise SystemExit(f"installed import failed rc={res.returncode}\nstdout={res.stdout}\nstderr={res.stderr}")
    return json.loads(res.stdout.strip().splitlines()[-1])


def mcp_handshake(exe: Path) -> tuple[bool, list[str], str, str | None]:
    """返回 (init_ok, 工具名列表, stderr 尾部, 握手自报的 serverInfo.version)。"""
    proc = subprocess.Popen([str(exe)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            cwd=tempfile.gettempdir(), env=clean_env())
    replies: list[dict] = []
    err_lines: list[str] = []

    def reader():
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("{"):
                try:
                    replies.append(json.loads(line))
                except Exception:
                    pass

    def err_reader():
        assert proc.stderr is not None
        for line in proc.stderr:
            err_lines.append(line.rstrip())

    threading.Thread(target=reader, daemon=True).start()
    threading.Thread(target=err_reader, daemon=True).start()
    try:
        assert proc.stdin is not None
        for obj in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "lce-installed-selfcheck", "version": "1.0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        ):
            proc.stdin.write(json.dumps(obj) + "\n")
            proc.stdin.flush()
        deadline = time.time() + 30
        while time.time() < deadline:
            if any(r.get("id") == 2 for r in replies):
                break
            time.sleep(0.2)
    finally:
        try:
            if proc.stdin:
                proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    init_reply = next((r for r in replies if r.get("id") == 1 and "result" in r), {})
    init_ok = bool(init_reply)
    handshake_version = ((init_reply.get("result") or {}).get("serverInfo") or {}).get("version")
    tools_reply = next((r for r in replies if r.get("id") == 2), {})
    names = [t.get("name") for t in (tools_reply.get("result") or {}).get("tools") or []]
    return init_ok, names, "\n".join(err_lines[-20:]), handshake_version


def main() -> int:
    info = probe_installed()
    file = info["file"]
    expected_names = info["tools"]
    in_site = "site-packages" in file.replace("\\", "/").lower()
    versions = {"module": info.get("version"), "dist": info.get("distVersion"), "mcpServer": info.get("serverVersion")}
    versions_equal = len(set(str(v) for v in versions.values())) == 1 and all(versions.values())
    print(f"[installed] import_file={file}")
    print(f"[installed] from_site_packages={in_site}")
    print(f"[installed] versions={versions} equal={versions_equal}")
    print(f"[installed] evidence_json={info['evidenceJson']}")
    print(f"[installed] declared_tools={len(expected_names)}")

    exe = Path(sys.executable).with_name("lce-specguard-mcp.exe")
    if not exe.is_file():
        alt = Path(sys.executable).with_name("lce-specguard-mcp")
        exe = alt if alt.is_file() else exe
    if not exe.is_file():
        print(f"[installed] console_script=MISSING ({exe})")
        return 3
    print(f"[installed] console_script={exe}")
    try:
        init_ok, names, stderr, handshake_version = mcp_handshake(exe)
    except Exception as exc:  # noqa: BLE001
        print(f"[installed] handshake_exception={exc}")
        return 4
    match = names == expected_names
    # 真实握手自报版本必须与模块/发行版本一致（04A 教训：汇总不等于证据）。
    handshake_matches = (handshake_version is not None
                         and str(handshake_version) == str(info.get("version")))
    print(f"[installed] initialize_ok={init_ok} tools={len(names)} match_declared={match}")
    print(f"[installed] handshake_version={handshake_version!r} matches_module={handshake_matches}")
    if not match:
        print("declared:", expected_names)
        print("actual:", names)
    if stderr.strip():
        print("server_stderr_tail:", stderr.strip()[-800:])
    ok = (in_site and info["evidenceJson"] and versions_equal and init_ok and match
          and len(names) == EXPECTED_TOOLS and handshake_matches)
    print(f"[installed] PASS={ok}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
