# -*- coding: utf-8 -*-
"""LCE-SpecGuard 核心底座。

面向嘉立创EDA专业版的跨器件手册语义与电气安全裕量审查及自动修复 Agent 的确定性工具层。

用法::

    from lce_specguard import LcedaCli, AgentToolkit

    cli = LcedaCli()
    sess = cli.open_project("sandbox_demo")
    tk = AgentToolkit(sess, cli)
    tk.boot()
    ctx = tk.extract_electrical_context()
    tk.apply_schematic_patch([...])
    cli.close(sess)
"""

from __future__ import annotations

from .cli_bridge import (
    BusinessError,
    CliError,
    LcedaCli,
    ProjectNotReadyError,
    Session,
    connect,
)
from .graph import ElectricalGraph, build_graph, find_ground_nets, find_power_nets
from .patch import PatchError, PatchExecutor, PatchFailed, Snapshot
from .transaction import (TransactionRecord, blocking_transactions, create_isolation_record,
                          list_transactions, resolve_isolation, validate_pcb_ticket)
from .schemas import TOOL_SCHEMAS
from .toolkit import AgentToolkit, ToolCall

# ---- 任务书 06：Agent 自主审查与修复闭环 ----
from .session_scope import SessionScope, OwnedSession
from .evidence_gate import (ContextView, gate_plan, evaluate_proposal,
                            classify_unsupported, SUPPORTED_OPS)
from .local_model import OllamaClient, LocalModelError, NotLocalEndpoint
from .agent_loop import (AgentLoop, SnapshotSource, LiveSource, TOOL_SPECS)

__version__ = "1.0.5"
__all__ = [
    "LcedaCli", "Session", "connect",
    "CliError", "BusinessError", "ProjectNotReadyError",
    "AgentToolkit", "ToolCall",
    "ElectricalGraph", "build_graph", "find_power_nets", "find_ground_nets",
    "PatchExecutor", "PatchError", "PatchFailed", "Snapshot",
    "TransactionRecord", "blocking_transactions", "list_transactions", "resolve_isolation",
    "validate_pcb_ticket", "create_isolation_record",
    "TOOL_SCHEMAS",
    # 06
    "SessionScope", "OwnedSession",
    "ContextView", "gate_plan", "evaluate_proposal", "classify_unsupported", "SUPPORTED_OPS",
    "OllamaClient", "LocalModelError", "NotLocalEndpoint",
    "AgentLoop", "SnapshotSource", "LiveSource", "TOOL_SPECS",
]
