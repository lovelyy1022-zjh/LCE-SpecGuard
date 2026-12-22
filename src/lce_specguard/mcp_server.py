# -*- coding: utf-8 -*-
"""标准 MCP Server（stdio 传输）。

挂载方式（Claude Code / Codex / DSH / 自研 Agent 通用）::

    {
      "mcpServers": {
        "lce-specguard": {
          "command": "python",
          "args": ["-m", "lce_specguard.mcp_server"],
          "env": { "PYTHONPATH": "/path/to/LCE-SpecGuard/src" }
        }
      }
    }

为什么用 lowlevel Server 而不是 MCPServer
    本机 MCP SDK 是 **2.x**。高层 `MCPServer`（v1 里叫 FastMCP）会从函数签名**自动推导**
    inputSchema，把 `**kwargs` 包成一层 `arguments` 对象——工具契约就变成了
    `{"arguments": {...}}`，对模型很不友好，也和我们手写的 `schemas.TOOL_SCHEMAS` 对不上。
    因此这里直接用 lowlevel `Server`，注册 `tools/list` 与 `tools/call` 两个处理器，
    **原样下发手写 schema**，保证工具契约干净、跨厂商可移植。

设计要点
    - 会话复用：一个进程内维持一条无头编辑器会话，避免每次调用都重开窗口。
    - 懒启动：`tools/list` 绝不拉起编辑器，只有真正取工程数据时才 open。
    - stdout 只留给协议帧，所有日志走 stderr。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

# 允许直接以脚本方式运行（python src/lce_specguard/mcp_server.py）
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    import mcp.types as types
    from mcp.server.lowlevel import NotificationOptions, Server
    from mcp.server.stdio import stdio_server
except ImportError as exc:  # pragma: no cover
    raise SystemExit(
        "需要 MCP Python SDK（2.x）：pip install 'mcp>=2'\n"
        f"当前导入失败：{exc}"
    ) from exc

from lce_specguard import AgentToolkit, LcedaCli, TOOL_SCHEMAS, __version__ as _PKG_VERSION
from lce_specguard.cli_bridge import CliError

# ------------------------------------------------------------------ 常量

SERVER_NAME = "lce-specguard"
# 与包版本共用同一来源：发行元数据、__version__ 与 MCP 握手版本不允许各自漂移。
SERVER_VERSION = _PKG_VERSION
SERVER_TITLE = "LCE-SpecGuard"
SERVER_DESCRIPTION = (
    "面向嘉立创EDA专业版的跨器件手册语义与电气安全裕量审查及自动修复 Agent 底座。"
    "提供原理图/PCB 读取、电气上下文聚合、原子化原理图补丁、ERC/DRC 闭环复验。"
)
SERVER_INSTRUCTIONS = (
    "推荐工作流：\n"
    "1) lceda_extract_electrical_context —— 建立电气上下文（器件画像 + 网络拓扑）\n"
    "2) 由模型判定跨器件电气规格冲突（跨电压域直连 / 开漏缺上拉 / 电容耐压不足 / 缺去耦）\n"
    "3) lceda_apply_schematic_patch —— 下发修复补丁（支持 dryRun 预演与 rollbackAfterVerify 取证）\n"
    "4) lceda_erc_check —— 解析明细，确认 errorCount == 0\n"
    "\n"
    "红线：ERC 判定必须看 errorCount，不要看原始 gatePassed —— strict 模式把 warning 也算不通过。"
)


# ------------------------------------------------------------------ 会话管理

class _Runtime:
    """进程内单例：持有 CLI 与当前工程的 toolkit。"""

    def __init__(self) -> None:
        self.cli: LcedaCli | None = None
        self.toolkit: AgentToolkit | None = None
        self.project: str | None = None

    def cli_or_create(self) -> LcedaCli:
        if self.cli is None:
            self.cli = LcedaCli()
        return self.cli

    def toolkit_for(self, project: str = "sandbox_demo") -> AgentToolkit:
        if self.toolkit is not None and self.project == project:
            return self.toolkit

        if self.toolkit is not None and self.cli is not None:
            try:
                self.cli.close(self.toolkit.session)
            except CliError:
                pass
            self.toolkit = None

        cli = self.cli_or_create()
        sess = cli.open_project(project)
        tk = AgentToolkit(sess, cli)
        tk.boot()
        self.toolkit = tk
        self.project = project
        return tk

    def shutdown(self) -> None:
        if self.toolkit is not None and self.cli is not None:
            try:
                self.cli.close(self.toolkit.session)
            except CliError:
                pass
        self.toolkit = None


_runtime = _Runtime()


# ------------------------------------------------------------------ 工具实现
#
# 每个处理器签名统一为 (arguments: dict) -> Any，返回可 JSON 序列化的结果。

def _need(args: dict, *keys: str) -> None:
    missing = [k for k in keys if k not in args or args[k] in (None, "")]
    if missing:
        raise ValueError(f"缺少必填参数: {', '.join(missing)}")


def _tk(args: dict) -> AgentToolkit:
    return _runtime.toolkit_for(args.get("project", "sandbox_demo"))


def h_extract_electrical_context(a: dict) -> Any:
    tk = _tk(a)
    ctx = tk.extract_electrical_context(
        include_coords=a.get("includeCoords", True),
        as_text=a.get("asText", False),
    )
    return ctx if isinstance(ctx, str) else ctx


def h_apply_schematic_patch(a: dict) -> Any:
    _need(a, "operations")
    return _tk(a).apply_schematic_patch(
        a["operations"],
        dry_run=a.get("dryRun", False),
        rollback_after_verify=a.get("rollbackAfterVerify", False),
        semantic_targets=a.get("semanticTargets"),
    )


def h_sch_read(a: dict) -> Any:
    return _tk(a).sch_read()


def h_pcb_read(a: dict) -> Any:
    return _tk(a).pcb_read()


def h_resolve_pin_anchor(a: dict) -> Any:
    _need(a, "at")
    return _tk(a).resolve_pin_anchor(a["at"])


def h_lib_search(a: dict) -> Any:
    _need(a, "keyword")
    return _tk(a).lib_search(a["keyword"], a.get("itemsOfPage", 10))


def h_sch_update_component(a: dict) -> Any:
    _need(a, "designator", "properties")
    return _tk(a).sch_update_component(a["designator"], a["properties"])


def h_sch_add_wire(a: dict) -> Any:
    _need(a, "line")
    return _tk(a).sch_add_wire(a["line"], a.get("net", ""))


def h_sch_add_net_label(a: dict) -> Any:
    _need(a, "net", "x", "y")
    return _tk(a).sch_add_net_label(a["net"], a["x"], a["y"], a.get("rotation", 0))


def h_sch_add_net_flag(a: dict) -> Any:
    _need(a, "net", "x", "y")
    return _tk(a).sch_add_net_flag(a["net"], a["x"], a["y"],
                                   a.get("type", "Power"), a.get("rotation", 0))


def h_sch_remove(a: dict) -> Any:
    return _tk(a).sch_remove(
        component_id=a.get("componentId"),
        component_ids=a.get("componentIds"),
        wire_ids=a.get("wireIds"),
        net_label_ids=a.get("netLabelIds"),
        net_flag_ids=a.get("netFlagIds"),
    )


def h_pcb_add_component(a: dict) -> Any:
    _need(a, "keyword", "layer", "x", "y")
    return _tk(a).pcb_add_component(a["keyword"], a["layer"], a["x"], a["y"],
                                    a.get("rotation", 0), a.get("designator"))


def h_pcb_move_component(a: dict) -> Any:
    _need(a, "primitiveId", "x", "y")
    return _tk(a).pcb_move_component(a["primitiveId"], a["x"], a["y"], a.get("rotation"))


def h_pcb_move_silk(a: dict) -> Any:
    _need(a, "attributeId", "x", "y")
    return _tk(a).pcb_move_silk(a["attributeId"], a["x"], a["y"])


def h_pcb_create_track(a: dict) -> Any:
    _need(a, "net", "layer", "startX", "startY", "endX", "endY")
    return _tk(a).pcb_create_track(
        a["net"], a["layer"], (a["startX"], a["startY"]),
        (a["endX"], a["endY"]), a.get("lineWidth", 10))


def h_pcb_modify_track(a: dict) -> Any:
    _need(a, "primitiveId", "property")
    return _tk(a).pcb_modify_track(a["primitiveId"], a["property"])


def h_pcb_delete_tracks(a: dict) -> Any:
    return _tk(a).pcb_delete_tracks(a.get("primitiveIds"), a.get("cleanupNet"))


def h_pcb_import_changes(a: dict) -> Any:
    # 任务书03A：MCP 入口与 Python 入口共用同一票据校验（toolkit 层），无票据/失效票据一律拒绝
    return _tk(a).pcb_import_changes(verified_by_transaction=a.get("verifiedByTransaction"))


def h_erc_check(a: dict) -> Any:
    return _tk(a).erc_errors()


def h_drc_check(a: dict) -> Any:
    return _tk(a).drc_check()


#: 工具名 -> 处理器
HANDLERS = {
    "lceda_extract_electrical_context": h_extract_electrical_context,
    "lceda_apply_schematic_patch": h_apply_schematic_patch,
    "lceda_sch_read": h_sch_read,
    "lceda_pcb_read": h_pcb_read,
    "lceda_resolve_pin_anchor": h_resolve_pin_anchor,
    "lceda_lib_search": h_lib_search,
    "lceda_sch_update_component": h_sch_update_component,
    "lceda_sch_add_wire": h_sch_add_wire,
    "lceda_sch_add_net_label": h_sch_add_net_label,
    "lceda_sch_add_net_flag": h_sch_add_net_flag,
    "lceda_sch_remove": h_sch_remove,
    "lceda_pcb_add_component": h_pcb_add_component,
    "lceda_pcb_move_component": h_pcb_move_component,
    "lceda_pcb_move_silk": h_pcb_move_silk,
    "lceda_pcb_create_track": h_pcb_create_track,
    "lceda_pcb_modify_track": h_pcb_modify_track,
    "lceda_pcb_delete_tracks": h_pcb_delete_tracks,
    "lceda_pcb_import_changes": h_pcb_import_changes,
    "lceda_erc_check": h_erc_check,
    "lceda_drc_check": h_drc_check,
}


def _build_tools() -> list[types.Tool]:
    """把手写 schema 转成 MCP Tool 对象（inputSchema 原样下发）。"""
    return [
        types.Tool(
            name=s["name"],
            description=s["description"],
            input_schema=s["inputSchema"],
        )
        for s in TOOL_SCHEMAS
    ]


_TOOLS = _build_tools()


# ------------------------------------------------------------------ Server

server: Server = Server(
    SERVER_NAME,
    version=SERVER_VERSION,
    title=SERVER_TITLE,
    description=SERVER_DESCRIPTION,
    instructions=SERVER_INSTRUCTIONS,
)


async def _on_list_tools(_ctx, _params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=_TOOLS)


async def _on_call_tool(_ctx, params: types.CallToolRequestParams) -> types.CallToolResult:
    name = params.name
    arguments = dict(params.arguments or {})

    handler = HANDLERS.get(name)
    if handler is None:
        return types.CallToolResult(
            is_error=True,
            content=[types.TextContent(type="text",
                                       text=f"未知工具: {name}；可用: {sorted(HANDLERS)}")],
        )

    try:
        result = handler(arguments)
        text = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, indent=2)
        return types.CallToolResult(
            is_error=False,
            content=[types.TextContent(type="text", text=text)],
        )
    except Exception as exc:  # noqa: BLE001 - 工具失败要作为结果返回，不能掀掉整个 server
        payload = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        return types.CallToolResult(
            is_error=True,
            content=[types.TextContent(type="text",
                                       text=json.dumps(payload, ensure_ascii=False))],
        )


# add_request_handler 是普通方法（不是装饰器），必须在函数定义之后显式注册
server.add_request_handler("tools/list", types.PaginatedRequestParams, _on_list_tools)
server.add_request_handler("tools/call", types.CallToolRequestParams, _on_call_tool)


# ------------------------------------------------------------------ 入口

async def serve() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await server.run(
            read_stream,
            write_stream,
            server.create_initialization_options(
                NotificationOptions(tools_changed=False),
            ),
        )


def main() -> None:
    import anyio

    print(f"[{SERVER_NAME}] v{SERVER_VERSION} starting (stdio, {len(_TOOLS)} tools)",
          file=sys.stderr, flush=True)
    try:
        anyio.run(serve)
    except KeyboardInterrupt:
        pass
    finally:
        _runtime.shutdown()


if __name__ == "__main__":
    main()
