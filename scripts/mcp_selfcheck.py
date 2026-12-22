"""MCP 协议自检：以子进程启动服务器，发送 initialize + tools/list 并核对工具名。
只走协议握手，不连接真实 EDA、不调用模型。退出码 0 = 协议与模式一致。"""
from __future__ import annotations
import json, subprocess, sys, threading, time
from pathlib import Path
WS = Path(__file__).resolve().parent.parent


def main() -> int:
    env_cmd = [sys.executable, "-m", "lce_specguard.mcp_server"]
    proc = subprocess.Popen(env_cmd, cwd=str(WS), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", env={**__import__("os").environ, "PYTHONPATH": str(WS / "src")})
    replies: list[dict] = []
    def _reader():
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line.startswith("{"):
                try:
                    replies.append(json.loads(line))
                except Exception:
                    pass
    th = threading.Thread(target=_reader, daemon=True); th.start()
    def send(obj):
        assert proc.stdin is not None
        proc.stdin.write(json.dumps(obj) + "\n"); proc.stdin.flush()
    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "lce-selfcheck", "version": "1.0"}}})
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
        deadline = time.time() + 30
        while time.time() < deadline:
            if any(r.get("id") == 2 for r in replies):
                break
            time.sleep(0.2)
    finally:
        try:
            if proc.stdin: proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    init_ok = any(r.get("id") == 1 and "result" in r for r in replies)
    tools_reply = next((r for r in replies if r.get("id") == 2), {})
    names = [t.get("name") for t in (tools_reply.get("result") or {}).get("tools") or []]
    sys.path.insert(0, str(WS / "src"))
    from lce_specguard import TOOL_SCHEMAS
    expected = [t["name"] for t in TOOL_SCHEMAS]
    match = names == expected
    print(f"[mcp-selfcheck] initialize_ok={init_ok} tools={len(names)} match_declared={match}")
    if names != expected:
        print("declared:", expected)
        print("actual:", names)
    return 0 if (init_ok and match) else 1


if __name__ == "__main__":
    raise SystemExit(main())
