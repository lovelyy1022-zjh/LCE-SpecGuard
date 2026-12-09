# -*- coding: utf-8 -*-
"""MCP Server 自检：走真实 stdio 协议，验证 list_tools / call_tool 都能通。

用法::

    python scripts/mcp_selfcheck.py                 # 只测协议层（不拉起编辑器）
    python scripts/mcp_selfcheck.py --live          # 额外跑一次真实工具调用
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(WORKSPACE / "src"))

from mcp import ClientSession, StdioServerParameters          # noqa: E402
from mcp.client.stdio import stdio_client                    # noqa: E402


async def run(live: bool) -> int:
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "lce_specguard.mcp_server"],
        env={"PYTHONPATH": str(WORKSPACE / "src")},
    )
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
            proto = getattr(init, "protocol_version", None) or getattr(init, "protocolVersion", None)
            print(f"server   : {info.name} v{info.version}")
            print(f"protocol : {proto}")

            tools = await session.list_tools()
            print(f"tools    : {len(tools.tools)}")
            for t in tools.tools:
                schema = getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}
                props = schema.get("properties", {})
                print(f"  - {t.name:<38} {len(props)} params")

            if not live:
                print("\n[协议层自检通过] 加 --live 可跑真实工具调用")
                return 0

            print("\n--- live: lceda_extract_electrical_context (555呼吸灯板) ---")
            res = await session.call_tool(
                "lceda_extract_electrical_context",
                {"project": "555呼吸灯板", "includeCoords": False},
            )
            text = "".join(c.text for c in res.content if c.type == "text")
            if getattr(res, "is_error", False) or getattr(res, "isError", False):
                print("FAILED:", text[:500])
                return 2
            ctx = json.loads(text)
            print(f"  components : {ctx['summary']['componentCount']}")
            print(f"  nets       : {ctx['summary']['netCount']}")
            print(f"  pins       : {ctx['summary']['pinCount']}")
            print(f"  dangling   : {ctx['summary']['danglingPinCount']}")
            print(f"  bytes      : {len(text)}")
            return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", action="store_true", help="额外跑一次真实工具调用")
    args = ap.parse_args()
    return asyncio.run(run(args.live))


if __name__ == "__main__":
    raise SystemExit(main())
