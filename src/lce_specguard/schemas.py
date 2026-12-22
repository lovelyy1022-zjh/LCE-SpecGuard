# -*- coding: utf-8 -*-
"""MCP 工具定义（Tool Definitions）。

这些 schema 同时被两处消费：
    - `mcp_server.py`：注册到标准 MCP Server
    - `scripts/probe_agent_loop.py --emit-mcp-schema`：导出给非 MCP 客户端

命名约定
    统一 `lceda_` 前缀，避免与宿主 Agent 的其他工具撞名。
"""

from __future__ import annotations

_STR = {"type": "string"}
_NUM = {"type": "number"}

#: 三个身份字段，几乎所有工具都要
IDENTITY = {
    "projectId": {**_STR, "description": "工程 UUID（dmt_Project.getCurrentProjectInfo().uuid）"},
    "schematicName": {**_STR, "description": "原理图名称，工程内唯一"},
    "pageName": {**_STR, "description": "图页名称，其所属原理图内唯一"},
}


def _identity(required: bool = True) -> dict:
    return {
        "type": "object",
        "properties": dict(IDENTITY),
        "required": list(IDENTITY) if required else [],
    }


TOOL_SCHEMAS: list[dict] = [
    # ---------------------------------------------------------- 高层工具
    {
        "name": "lceda_extract_electrical_context",
        "description": (
            "【核心】一次性聚合输出结构化的器件电气画像与网络拓扑表，专为大模型上下文优化。"
            "每个器件给出：位号、器件名、Value、LCSC 编号、MPN、封装，以及每个引脚的 "
            "pinNumber/pinName/net/x/y/side；同时给出按网络聚合的 Net-Centric 连接表。"
            "相比 lceda_sch_read 丢弃了 bodyBBox/direction/length 等渲染噪声，Token 占用约降低 75%。"
            "审查跨器件电气规格冲突前，应优先调用本工具建立电气上下文。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **IDENTITY,
                "includeCoords": {
                    "type": "boolean", "default": True,
                    "description": "是否保留引脚 x/y/side。纯电气推理可设 false 再省约 30%",
                },
                "asText": {
                    "type": "boolean", "default": False,
                    "description": "返回紧凑纯文本而非 JSON，供不支持结构化输入的模型使用",
                },
            },
            "required": list(IDENTITY),
        },
    },
    {
        "name": "lceda_apply_schematic_patch",
        "description": (
            "【核心】下发原子化原理图修复补丁。支持的操作："
            "set_param（改阻值/容值/耐压）、add_wire（加导线）、add_net_label（加网络标签）、"
            "add_net_flag（加电源/地符号）、add_pullup（引脚外延+上拉电阻到指定电源网络）、"
            "add_decoupling（电源引脚加去耦电容到地）。"
            "执行后自动走双等待屏障、解析 ERC 明细（过滤 fatalError/error）；普通提交只写原理图、不自动同步 PCB（显式同步走票据入口 lceda_pcb_import_changes）。可传 semanticTargets 请求语义修复验证。"
            "任一操作失败会**自动回滚**本次新建的全部图元，不留半成品。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                **IDENTITY,
                "operations": {
                    "type": "array",
                    "description": "操作列表，按顺序执行",
                    "items": {
                        "type": "object",
                        "properties": {
                            "op": {
                                "type": "string",
                                "enum": ["set_param", "add_wire", "add_net_label",
                                         "add_net_flag", "add_pullup", "add_decoupling"],
                            },
                            "designator": {**_STR, "description": "set_param: 目标位号"},
                            "properties": {"type": "object",
                                           "description": "set_param: 要写入的属性，如 {\"Value\":\"100nF\"}"},
                            "line": {"type": "array", "description": "add_wire: 折线顶点 [[x,y],...]"},
                            "net": {**_STR, "description": "网络名"},
                            "x": _NUM, "y": _NUM,
                            "type": {**_STR, "enum": ["Power", "Ground", "AnalogGround", "ProtectGround"]},
                            "rotation": _NUM,
                            "at": {**_STR, "description": "add_pullup/add_decoupling: 锚点引脚，如 U1.SDA"},
                            "to": {**_STR, "description": "add_pullup: 上拉到的电源网络；add_decoupling: 接地网络"},
                            "keyword": {**_STR, "description": "库搜索关键字（器件型号）"},
                            "value": {**_STR, "description": "器件参数，如 4.7k / 100nF"},
                        },
                        "required": ["op"],
                    },
                },
                "dryRun": {
                    "type": "boolean", "default": False,
                    "description": "只做前置解析（搜库/取引脚坐标），不写任何图元",
                },
                "rollbackAfterVerify": {
                    "type": "boolean", "default": False,
                    "description": "复验通过后自动回滚，用于取证与演示，保证工程可反复干净复现",
                },
                "semanticTargets": {
                    "type": "array",
                    "description": "可选语义修复目标（任务书04）：运行时审查发现生成的目标契约，每项含 targetId/category 及类别字段（missing_pullup: net/supplyNet/resistanceOhms; missing_decoupling: net/groundNet; insufficient_voltage_derating: designator/thresholdV/evidenceId?(引用包内预核实证据表，目标自带 evidenceTable 不被采信); over_voltage_direct_drive: net/source/target（bounds/divider 声明字段本轮不采信，跨压判 unsupported））。不传=未请求语义验证。",
                    "items": {"type": "object"},
                },
            },
            "required": [*IDENTITY, "operations"],
        },
    },

    # ---------------------------------------------------------- 读取
    {
        "name": "lceda_sch_read",
        "description": "读取原理图全部器件、引脚真实坐标（getGeometry）、导线、网络标签与完整网表。"
                       "原始全量输出较大，给大模型推理请优先用 lceda_extract_electrical_context。",
        "inputSchema": _identity(),
    },
    {
        "name": "lceda_pcb_read",
        "description": "读取 PCB 全部器件、焊盘、走线、过孔、板框与网络清单。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _STR, "pcbUuid": _STR},
            "required": ["projectId", "pcbUuid"],
        },
    },
    {
        "name": "lceda_resolve_pin_anchor",
        "description": "把 'U1.SDA' 解析成该引脚的真实几何锚点（x/y/side/net）。"
                       "这是引脚坐标的唯一可信来源，内部只调 SCH_SourcePin.getGeometry。",
        "inputSchema": {
            "type": "object",
            "properties": {**IDENTITY, "at": {**_STR, "description": "引脚引用，如 U1.SDA"}},
            "required": [*IDENTITY, "at"],
        },
    },
    {
        "name": "lceda_lib_search",
        "description": "系统库模糊搜索器件，返回型号、LCSC 编号、封装与关键属性。",
        "inputSchema": {
            "type": "object",
            "properties": {"keyword": _STR, "itemsOfPage": {"type": "number", "default": 10}},
            "required": ["keyword"],
        },
    },

    # ---------------------------------------------------------- 原理图写入
    {
        "name": "lceda_sch_update_component",
        "description": "修改原理图器件参数（Value/Tolerance/Voltage Rating 等）。"
                       "保留键 Symbol/Device/Footprint/Unique ID 会被拒绝。",
        "inputSchema": {
            "type": "object",
            "properties": {
                **IDENTITY,
                "designator": {**_STR, "description": "位号，如 C5"},
                "properties": {"type": "object", "description": "如 {\"Value\":\"100nF\",\"Voltage Rating\":\"16V\"}"},
            },
            "required": [*IDENTITY, "designator", "properties"],
        },
    },
    {
        "name": "lceda_sch_add_wire",
        "description": "新增原理图导线。端点必须与引脚连接点坐标完全一致才会连通（接口不吸附），仅接受水平/垂直段。",
        "inputSchema": {
            "type": "object",
            "properties": {**IDENTITY, "line": {"type": "array"}, "net": _STR},
            "required": [*IDENTITY, "line"],
        },
    },
    {
        "name": "lceda_sch_add_net_label",
        "description": "在指定坐标放置网络标签（Net Label）。",
        "inputSchema": {
            "type": "object",
            "properties": {**IDENTITY, "net": _STR, "x": _NUM, "y": _NUM, "rotation": _NUM},
            "required": [*IDENTITY, "net", "x", "y"],
        },
    },
    {
        "name": "lceda_sch_add_net_flag",
        "description": "放置网络符号（电源/地）。注意字段名是 type，取值 Power/Ground/AnalogGround/ProtectGround。",
        "inputSchema": {
            "type": "object",
            "properties": {
                **IDENTITY, "net": _STR, "x": _NUM, "y": _NUM,
                "type": {**_STR, "enum": ["Power", "Ground", "AnalogGround", "ProtectGround"]},
                "rotation": _NUM,
            },
            "required": [*IDENTITY, "net", "x", "y"],
        },
    },
    {
        "name": "lceda_sch_remove",
        "description": "删除原理图器件/导线/网络标签/网络符号。删除顺序由底座强制为：标签/符号 -> 导线 -> 器件。",
        "inputSchema": {
            "type": "object",
            "properties": {
                **IDENTITY,
                "componentId": _STR,
                "componentIds": {"type": "array", "items": _STR},
                "wireIds": {"type": "array", "items": _STR},
                "netLabelIds": {"type": "array", "items": _STR},
                "netFlagIds": {"type": "array", "items": _STR},
            },
            "required": list(IDENTITY),
        },
    },

    # ---------------------------------------------------------- PCB 写入
    {
        "name": "lceda_pcb_add_component",
        "description": "在 PCB 上从系统库放置器件（beta）。位号自动分配，可传 designator 在放置后改写。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR, "keyword": _STR,
                "layer": {"type": "number", "description": "1=顶层 2=底层"},
                "x": _NUM, "y": _NUM, "rotation": _NUM, "designator": _STR,
            },
            "required": ["projectId", "pcbUuid", "keyword", "layer", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_move_component",
        "description": "移动/旋转 PCB 器件（beta）。焊盘坐标随之更新。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR, "primitiveId": _STR,
                "x": _NUM, "y": _NUM, "rotation": _NUM,
            },
            "required": ["projectId", "pcbUuid", "primitiveId", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_move_silk",
        "description": "移动器件丝印（位号 Attribute 图元）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR, "attributeId": _STR, "x": _NUM, "y": _NUM,
            },
            "required": ["projectId", "pcbUuid", "attributeId", "x", "y"],
        },
    },
    {
        "name": "lceda_pcb_create_track",
        "description": "创建 PCB 走线。必须用位置参数（net, layer, startX, startY, endX, endY, lineWidth）——"
                       "传对象参数会被判为「坐标必须是有限数值」。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR, "net": _STR,
                "layer": {"type": "number"}, "startX": _NUM, "startY": _NUM,
                "endX": _NUM, "endY": _NUM, "lineWidth": _NUM,
            },
            "required": ["projectId", "pcbUuid", "net", "layer",
                         "startX", "startY", "endX", "endY"],
        },
    },
    {
        "name": "lceda_pcb_modify_track",
        "description": "修改走线属性（lineWidth/net/layer/端点/primitiveLock）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR, "primitiveId": _STR, "property": {"type": "object"},
            },
            "required": ["projectId", "pcbUuid", "primitiveId", "property"],
        },
    },
    {
        "name": "lceda_pcb_delete_tracks",
        "description": "删除走线：按图元 ID 列表或按网络名整网清理。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "projectId": _STR, "pcbUuid": _STR,
                "primitiveIds": {"type": "array", "items": _STR}, "cleanupNet": _STR,
            },
            "required": ["projectId", "pcbUuid"],
        },
    },
    {
        "name": "lceda_pcb_import_changes",
        "description": "把原理图变更导入 PCB（force=true，跳过弹窗并等待完成），用于消除 Netlist Error。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _STR, "pcbUuid": _STR},
            "required": ["projectId", "pcbUuid"],
        },
    },

    # ---------------------------------------------------------- 复验
    {
        "name": "lceda_erc_check",
        "description": "触发原理图 ERC 并**解析明细**：返回 passed（仅当 0 个 fatalError/error）、"
                       "errorCount、warningCount、逐条违规（type/rule/涉及位号与引脚）。"
                       "注意 strict=true 下 warning 也会让原始门禁为 false，不要直接信布尔值。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _STR, "pageUuid": _STR},
            "required": ["projectId", "pageUuid"],
        },
    },
    {
        "name": "lceda_drc_check",
        "description": "触发 PCB DRC：返回原始门禁 + 结构化明细（分组计数 + 每条违规的规则名/错误类型/坐标/涉及图元）。",
        "inputSchema": {
            "type": "object",
            "properties": {"projectId": _STR, "pcbUuid": _STR},
            "required": ["projectId", "pcbUuid"],
        },
    },
]


def tool_names() -> list[str]:
    return [t["name"] for t in TOOL_SCHEMAS]


def as_payload() -> dict:
    """导出用的完整 payload。"""
    return {
        "schemaVersion": "1.1",
        "generatedBy": "lce_specguard.schemas",
        "target": {
            "product": "嘉立创EDA专业版 / JLCEDA Pro",
            "transport": "lceda-pro invoke --session <id> --code-file <js>",
        },
        "tools": TOOL_SCHEMAS,
    }
