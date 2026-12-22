# -*- coding: utf-8 -*-
"""有限轮工具决策循环（任务书 06 §3.2.1–3.2.4）。

设计要点
    1. **默认只读**：``allow_write=False`` 时写工具一律被闸门拒绝，模型无法自行
       提升权限——权限只由调用方的显式参数决定，且不在模型可写字段里。
    2. **有限轮**：``max_rounds`` 硬上限；另有总超时、单轮超时与重复请求检测
       （同一 tool+args 连续重复即判「循环」并终止）。
    3. **结构化工具协议**：模型每轮只能输出一个 JSON 对象，形如
       ``{"thought": ..., "tool": ..., "args": {...}}``；工具名与参数由
       ``TOOL_SPECS`` 约束，未知工具直接作为错误结果回传，而不是崩溃。
    4. **结果回传**：每个工具的真实返回都追加进对话，模型必须基于真实结果做下一
       步决策（这是「模型驱动」与「单次提示」的分水岭）。
    5. **最终事实由程序核定**：报告里的执行/ERC/网表/语义/回滚结论一律取自执行器
       返回值与闸门判定，模型文本只作为「模型自述」单列，不能改写事实。

两种证据源
    - ``SnapshotSource``：冻结的 context_snapshot.json，只读、可离线复跑；
    - ``LiveSource``：真实无头编辑器会话（一次性副本），可执行受控写入。

调用层说明
    本模块不直接发 HTTP；模型调用经 ``OllamaClient``（Ollama /api/chat）。
    MCP 是给外部 Agent 用的另一种接入方式，两者共用 ``AgentToolkit`` 与
    ``PatchExecutor``，但本轮的实测轨迹走 Python 直连。
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .evidence_gate import ContextView, gate_plan, classify_unsupported

#: 本轮 Agent 暴露给模型的工具（全部只读 + 一个受控提案工具）
TOOL_SPECS: dict[str, dict] = {
    "read_context": {
        "desc": "读取当前电路电气上下文摘要（器件数/网络数/悬空引脚数/网络名列表）。",
        "args": {},
    },
    "get_net_evidence": {
        "desc": "请求某个网络的完整成员证据（引脚清单、成员位号、网络上电容/电阻）。",
        "args": {"net": "网络名"},
    },
    "get_pin_evidence": {
        "desc": "请求某个器件的全部引脚及其所属网络。",
        "args": {"designator": "位号"},
    },
    "propose_fix": {
        "desc": "提出一条修复意图。仅允许 add_pullup / add_decoupling。",
        "args": {"op": "add_pullup|add_decoupling", "at": "位号.引脚",
                 "net": "目标网络", "to": "电源网络或 GND",
                 "value": "阻值或容值（按项目筛查区间）",
                 "findingId": "对应发现编号", "evidence": "依据说明"},
    },
    "finalize": {
        "desc": "结束审查并给出结论。",
        "args": {"findings": "发现数组", "summary": "一句话总结"},
    },
}

#: 每轮最多允许的连续重复请求次数（超过判循环）
MAX_REPEAT = 2
#: 相邻动作的周期检测窗口：A→B→A→B 这类振荡也算循环
CYCLE_WINDOW = 6


class LoopAbort(RuntimeError):
    """循环被硬性终止（超时/轮次耗尽/循环/模型不可用）。"""


@dataclass
class Round:
    index: int
    startedAt: float
    elapsedMs: int = 0
    raw: str = ""
    parsed: dict | None = None
    tool: str = ""
    args: dict = field(default_factory=dict)
    result: Any = None
    error: str = ""
    parseOk: bool = False

    def as_dict(self) -> dict:
        return {
            "index": self.index,
            "elapsedMs": self.elapsedMs,
            "tool": self.tool,
            "args": self.args,
            "parseOk": self.parseOk,
            "error": self.error,
            "resultSummary": _summarize(self.result),
            "raw": self.raw[:4000],
        }


def _summarize(value: Any, limit: int = 1200) -> Any:
    try:
        text = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        text = str(value)
    if len(text) <= limit:
        return value
    return text[:limit] + "…(truncated)"


# ------------------------------------------------------------------ 证据源

class SnapshotSource:
    """冻结快照证据源：只读、可离线复跑。"""

    kind = "snapshot"

    def __init__(self, snapshot: dict, *, case_name: str = "") -> None:
        self.snapshot = snapshot or {}
        self.case_name = case_name
        self.view = ContextView(self.snapshot)
        self._live = None

    def read_context(self) -> dict:
        s = self.snapshot.get("summary") or {}
        erc = self.snapshot.get("erc") or {}
        return {
            "componentCount": s.get("componentCount"),
            "netCount": s.get("netCount"),
            "pinCount": s.get("pinCount"),
            "danglingPinCount": s.get("danglingPinCount"),
            "nets": sorted(self.view.nets),
            "erc": {"errorCount": erc.get("errorCount"),
                    "warningCount": erc.get("warningCount")},
            "mode": "snapshot-readonly",
        }

    def context_fingerprint(self) -> str:
        """当前快照指纹（证据绑定的依据）。"""
        return _fingerprint(self.snapshot)

    def get_net_evidence(self, net: str) -> dict:
        if not self.view.has_net(net):
            return {"ok": False, "error": f"网络 {net!r} 不存在",
                    "knownNets": sorted(self.view.nets)}
        return {
            "ok": True, "net": net,
            "pins": self.view.net_members(net),
            "designators": self.view.net_designators(net),
            "capacitors": self.view.all_caps_on(net),
            "icPowerLoads": self.view.ic_power_loads(net),
        }

    def get_pin_evidence(self, designator: str) -> dict:
        comp = self.view.components.get(designator)
        if not comp:
            return {"ok": False, "error": f"器件 {designator!r} 不存在",
                    "knownDesignators": sorted(self.view.components)}
        return {"ok": True, "designator": designator,
                "name": comp.get("name"), "value": comp.get("value"),
                "footprint": comp.get("footprint"),
                "pins": [{"pinNumber": p.get("pinNumber"), "pinName": p.get("pinName"),
                          "net": p.get("net")} for p in comp.get("pins") or []]}

    def execute_plan(self, plan: dict) -> dict:
        """快照模式不执行写入：返回明确的「未执行」事实，不伪装成功。"""
        return {"executed": False,
                "reason": "快照只读模式不执行写入（未打开编辑器、未改动任何工程）",
                "operations": plan.get("operations") or [],
                "mode": "snapshot-readonly"}


class LiveSource:
    """真实无头会话证据源（一次性副本），可执行受控写入。"""

    kind = "live"

    def __init__(self, toolkit: Any, *, allow_write: bool = False,
                 rollback_after_verify: bool = True,
                 logger: Callable[[str], None] | None = None,
                 expected_identity: dict | None = None,
                 session_audit: Callable[[], dict] | None = None) -> None:
        self.tk = toolkit
        self.allow_write = allow_write
        self.rollback_after_verify = rollback_after_verify
        self.log = logger or (lambda _m: None)
        self._ctx_cache: dict | None = None
        self.expected_identity = expected_identity or None
        # 任务书 06 R5 整改：动态会话盘点回调（每次补丁前都会重新调用）
        self._session_audit = session_audit

    def _ctx(self) -> dict:
        if self._ctx_cache is None:
            self._ctx_cache = self.tk.extract_electrical_context(include_coords=False)
        return self._ctx_cache

    def context_fingerprint(self) -> str:
        """当前现场指纹（证据绑定的依据）。"""
        return _fingerprint(self._ctx())

    def session_id(self) -> str:
        """本证据源实际使用的会话 id（与登记会话交叉核对用）。"""
        fn = getattr(self.tk, "session_id", None)
        if callable(fn):
            try:
                return str(fn() or "")
            except Exception:  # noqa: BLE001
                return ""
        sess = getattr(self.tk, "session", "")
        return str(getattr(sess, "session_id", sess) or "")

    def current_project_uuid(self) -> str | None:
        """用编辑器接口取当前工程 UUID（不复用请求值/缓存）。"""
        fn = getattr(self.tk, "current_project_uuid", None)
        if callable(fn):
            return fn()
        return None

    def session_audit(self) -> dict:
        """动态盘点当前活动会话（任务书 06 R5 整改）。

        每次调用都重新走只读盘点，**不复用启动时的结果**——建图与模型推理期间
        用户可能新开编辑器，只有写前重新盘点才能发现冲突。
        """
        if not callable(self._session_audit):
            return {"ok": False,
                    "error": "未注入动态会话盘点回调，无法确认是否存在会话冲突"}
        return self._session_audit()

    @property
    def view(self) -> ContextView:
        return ContextView(self._ctx())

    def read_context(self) -> dict:
        ctx = self._ctx()
        s = ctx.get("summary") or {}
        return {
            "componentCount": s.get("componentCount"),
            "netCount": s.get("netCount"),
            "pinCount": s.get("pinCount"),
            "danglingPinCount": s.get("danglingPinCount"),
            "nets": sorted(self.view.nets),
            "mode": "live-readonly" if not self.allow_write else "live-write-authorized",
        }

    def get_net_evidence(self, net: str) -> dict:
        v = self.view
        if not v.has_net(net):
            return {"ok": False, "error": f"网络 {net!r} 不存在", "knownNets": sorted(v.nets)}
        return {"ok": True, "net": net, "pins": v.net_members(net),
                "designators": v.net_designators(net),
                "capacitors": v.all_caps_on(net),
                "icPowerLoads": v.ic_power_loads(net)}

    def get_pin_evidence(self, designator: str) -> dict:
        v = self.view
        comp = v.components.get(designator)
        if not comp:
            return {"ok": False, "error": f"器件 {designator!r} 不存在",
                    "knownDesignators": sorted(v.components)}
        return {"ok": True, "designator": designator,
                "name": comp.get("name"), "value": comp.get("value"),
                "footprint": comp.get("footprint"),
                "pins": [{"pinNumber": p.get("pinNumber"), "pinName": p.get("pinName"),
                          "net": p.get("net")} for p in comp.get("pins") or []]}

    def execute_plan(self, plan: dict) -> dict:
        """在一次性副本上执行放行的操作，写前回读、写后复验、回滚后留证。

        任务书 06 整改 P0：
        - **动作执行**与**整体成功**分离：``executed`` 只表示是否真的调用了写接口，
          ``ok`` 表示整笔事务是否成功；MANUAL_REVIEW、语义失败、回滚失败、恢复不明
          一律 ``ok=false`` 且带 ``stopWriting`` 标记，调用方必须停写。
        - 混合/非法计划（``rejectedWholePlan``）与非严格空目标一律零写入。
        """
        # 整体拒绝的计划：绝不调用写接口
        if plan.get("rejectedWholePlan"):
            return {"executed": False, "ok": False,
                    "reason": "计划含被拒条目，按 strict 语义整份作废，未调用写接口",
                    "planVerdict": plan.get("planVerdict"),
                    "stopWriting": True, "blockedReason": "plan_rejected"}
        ops = plan.get("operations") or []
        targets = plan.get("semanticTargets") or []
        if not ops:
            return {"executed": False, "ok": False, "reason": "闸门未放行任何操作",
                    "blockedReason": "gate_no_operations"}
        if not self.allow_write:
            return {"executed": False, "ok": False, "reason": "本次运行未授予写权限",
                    "blockedReason": "write_not_authorized"}
        # 每条操作必须有对应语义目标，否则等于"裸传"
        if len(targets) != len(ops):
            return {"executed": False, "ok": False,
                    "reason": f"操作数({len(ops)})与语义目标数({len(targets)})不一致，"
                              f"禁止裸传/部分匹配",
                    "stopWriting": True, "blockedReason": "target_count_mismatch"}

        # ---- 任务书 06 R2 整改 4：最终写入前逐项重核绑定 ----
        # 首轮只比较数量，等长的"错网目标"或把操作换成 set_param 都能通过。
        binding_problems = _verify_plan_binding(ops, targets, self._ctx())
        if binding_problems:
            return {"executed": False, "ok": False, "stopWriting": True,
                    "reason": "最终写入前绑定复核不通过，零写入",
                    "blockedReason": "binding_mismatch",
                    "bindingProblems": binding_problems}

        # 写前回读：现场必须仍与计划依据一致（重新取上下文并与缓存比对）
        before_fp = _fingerprint(self._ctx())
        try:
            fresh = self.tk.extract_electrical_context(include_coords=False)
        except Exception as exc:  # noqa: BLE001
            return {"executed": False,
                    "ok": False, "stopWriting": True,
                    "blockedReason": "readback_failed",
                    "reason": f"写前回读失败，拒绝写入: {type(exc).__name__}: {exc}"}
        fresh_fp = _fingerprint(fresh)
        if fresh_fp != before_fp:
            return {"executed": False,
                    "ok": False, "stopWriting": True,
                    "blockedReason": "context_changed_before_patch",
                    "reason": "写前回读与计划依据不一致（现场已变化），拒绝写入并需重新取证",
                    "beforeFingerprint": before_fp, "freshFingerprint": fresh_fp}
        self._ctx_cache = fresh

        # ---- 任务书 06 R4/R5 整改：补丁前用与注入前**共用**的身份检查 ----
        # 覆盖会话所有权、编辑器权威工程 UUID、上下文四项身份（缺失即失败），
        # 以及**动态会话盘点**（建图/推理期间用户可能新开编辑器）。
        if self.expected_identity:
            id_check = verify_live_identity(self, self.expected_identity, fresh)
            if not id_check["ok"]:
                stage = id_check.get("stage")
                if stage == "session_conflict":
                    reason = "补丁前会话盘点发现外部活动会话，零写入"
                    blocked = "session_conflict_before_patch"
                elif stage in ("session_audit_failed", "session_audit_unavailable"):
                    reason = "补丁前会话盘点失败，无法确认冲突，零写入"
                    blocked = "session_audit_failed_before_patch"
                elif stage == "session_not_active":
                    reason = "补丁前自有会话不在活动列表，零写入"
                    blocked = "session_not_active_before_patch"
                else:
                    reason = "补丁前身份核对未通过，零写入"
                    blocked = "identity_conflict_before_patch"
                return {"executed": False, "ok": False, "stopWriting": True,
                        "reason": reason,
                        "blockedReason": blocked,
                        "identityProblems": id_check["problems"],
                        "identityEvidence": id_check["source"]}

        # ---- 任务书 06 R3 整改 2：用新鲜上下文与严格策略重建计划并逐项核对 ----
        # 首轮只比较「两个可变字段是否相等」，于是同时把 op.value 与
        # target.expectedValue 改成 5.1k（或 op.to 与 target.supplyNet 改成
        # VBUS）就能骗过一致性检查。现在从**现场**重新走一遍严格策略闸门，
        # 用重建出的 operation / semanticTarget 逐项比对传入值。
        rebuild_problems = _rebuild_and_verify_plan(ops, targets, fresh)
        if rebuild_problems:
            return {"executed": False, "ok": False, "stopWriting": True,
                    "reason": "写前严格重建核对不通过，零写入",
                    "blockedReason": "rebuild_mismatch",
                    "bindingProblems": rebuild_problems}

        self.log(f"  [exec] {len(ops)} 条操作 rollback_after_verify={self.rollback_after_verify}")
        try:
            result = self.tk.apply_schematic_patch(
                ops, rollback_after_verify=self.rollback_after_verify,
                semantic_targets=targets)
        except Exception as exc:  # noqa: BLE001
            return {"executed": True, "ok": False, "stopWriting": True,
                    "error": f"{type(exc).__name__}: {exc}"}
        self._ctx_cache = None  # 写后上下文已变，下次重新取

        ver = result.get("verification") or {}
        rb = result.get("rollback") or {}
        status = result.get("status")
        manual = bool(result.get("manualReviewRequired"))
        sem_ok = ver.get("semanticRepairVerified")
        rb_ok = rb.get("verified")
        rb_consistent = rb.get("consistent")
        action_ok = bool((result.get("execution") or {}).get("success"))
        erc_ok = ver.get("ercPassed")
        netlist_ok = ver.get("netlistReadPassed")
        expected_ok = ver.get("expectedChangesPassed")
        erc_count = (ver.get("erc") or {}).get("errorCount")
        exec_applied = (result.get("execution") or {}).get("appliedCount")
        applied = result.get("applied")
        sv = ver.get("semanticVerification") or {}
        sv_targets = sv.get("targets") or []
        want_ids = [str(t.get("targetId") or "") for t in targets]
        got_ids = [str(t.get("targetId") or "") for t in sv_targets]
        sv_complete = (bool(sv_targets) and len(sv_targets) == len(targets)
                       and got_ids == want_ids
                       and all(t.get("status") == "passed" for t in sv_targets)
                       and all(t.get("preconditionVerified") is True
                               and t.get("postconditionVerified") is True
                               for t in sv_targets))
        rb_diffs = rb.get("differences")

        # ---- 任务书 06 R2 整改 5：逐项判定，任一不成立即非成功 ----
        # 首轮只查 action/semantic/rollback.verified，导致 ERC 失败、网表失败、
        # rollback.consistent=false、set_param 非法计划都能返回 ok=true。
        # 任务书 06 R3 整改 3：再补「执行数 / 逐目标身份与结果 / ERC 实数 /
        # 验证总结果 / 回滚无差异」，证据缺失或矛盾一律失败并停写。
        checks: dict[str, bool] = {
            "actionExecuted": action_ok,
            "appliedCountMatches": (isinstance(exec_applied, int)
                                   and isinstance(applied, int)
                                   and exec_applied == applied == len(ops) > 0),
            "ercPassed": erc_ok is True,
            "ercErrorCountZero": isinstance(erc_count, int) and erc_count == 0,
            "ercConsistent": ((erc_ok is True) == (erc_count == 0))
                             if isinstance(erc_count, int) else False,
            "netlistReadPassed": netlist_ok is True,
            "expectedChangesPassed": expected_ok is True,
            "semanticRepairVerified": sem_ok is True,
            "semanticTargetsComplete": bool(sv_complete),
            "verificationPassed": ver.get("passed") is True,
            "rollbackVerified": rb_ok is True,
            "rollbackConsistent": rb_consistent is True,
            "rollbackNoDifferences": not (rb_diffs or []),
            "notManualReview": not manual,
            "statusTerminalOk": status in ("ROLLED_BACK", "COMMITTED"),
            # 验证后回滚模式：必须是 ROLLED_BACK；COMMITTED 说明没回滚，不可接受
            "rollbackModeSatisfied": (status == "ROLLED_BACK"
                                      if self.rollback_after_verify
                                      else status in ("ROLLED_BACK", "COMMITTED")),
        }
        failed_checks = [k for k, v in checks.items() if not v]
        overall_ok = not failed_checks
        # 恢复状态是否明确：回滚核验 + 一致性都 true 且非 MANUAL_REVIEW
        recovery_unknown = not (rb_ok is True and rb_consistent is True
                                and not manual and status is not None)
        return {
            "executed": True,
            "ok": overall_ok,
            "actionExecuted": action_ok,
            "overallSuccess": overall_ok,
            "recoveryUnknown": recovery_unknown,
            "stopWriting": bool(recovery_unknown or not overall_ok),
            "successChecks": checks,
            "failedChecks": failed_checks,
            "transactionId": result.get("transactionId"),
            "status": status,
            "applied": result.get("applied"),
            "verification": {
                "ercPassed": erc_ok,
                "ercErrorCount": (ver.get("erc") or {}).get("errorCount"),
                "gatePassed": (ver.get("erc") or {}).get("gatePassed"),
                "warningCount": (ver.get("erc") or {}).get("warningCount"),
                "netlistReadPassed": netlist_ok,
                "expectedChangesPassed": expected_ok,
                "semanticRepairVerified": sem_ok,
                "semanticVerification": ver.get("semanticVerification"),
            },
            "rollback": {
                "verified": rb_ok,
                "consistent": rb_consistent,
                "differences": rb.get("differences"),
            },
            "manualReviewRequired": manual,
            "errors": result.get("errors"),
        }


def _fingerprint(ctx: dict) -> str:
    import hashlib
    payload = json.dumps(ctx, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode()).hexdigest()


#: 本轮允许写入的操作类型（与 evidence_gate.SUPPORTED_OPS 保持一致）
_ALLOWED_WRITE_OPS = ("add_pullup", "add_decoupling")


#: 现场身份必须核实的字段（缺任何一个都不得继续）
IDENTITY_FIELDS = ("projectId", "pageUuid", "schematicName", "pageName")


def session_audit_problems(audit: Any, expected: dict | None) -> dict:
    """核对**动态**会话盘点结果（任务书 06 R5 整改）。

    任务书 06 第 2 节要求"存在会话冲突时停止写入"。R4 只在启动与关闭阶段盘点，
    建图与模型推理期间用户可能新开编辑器，因此注入前与每次补丁前都必须重新盘点。

    验收条件（对应 verify_current 末尾四个场景）：
      - 盘点抛错 / 返回 ok=false      -> 阻断（stage=session_audit_failed）
      - 自有会话不在活动列表（已消失）  -> 阻断（stage=session_not_active）
      - 存在外部活动会话              -> 阻断（stage=session_conflict）
      - 盘点成功、自有会话在用且归属一致、无外部会话 -> 放行

    返回 ``{"ok": bool, "stage": str|None, "problems": [...], "evidence": {...}}``。
    """
    want_sid = str((expected or {}).get("sessionId") or "")
    if audit is None:
        return {"ok": False, "stage": "session_audit_failed",
                "problems": ["未提供会话盘点结果，无法确认是否存在会话冲突"],
                "evidence": {"audit": None}}
    if not isinstance(audit, dict):
        return {"ok": False, "stage": "session_audit_failed",
                "problems": [f"会话盘点结果格式异常: {type(audit).__name__}"],
                "evidence": {"audit": audit}}
    if not audit.get("ok"):
        return {"ok": False, "stage": "session_audit_failed",
                "problems": [f"会话盘点失败: {audit.get('error') or '未知错误'}"],
                "evidence": {"audit": audit}}

    active = list(audit.get("active") or [])
    foreign = list(audit.get("foreign") or [])
    active_ids = [str((s or {}).get("sessionId") or "") for s in active]
    evidence = {"expectedSessionId": want_sid, "activeSessionIds": active_ids,
                "foreignSessionIds": [str((s or {}).get("sessionId") or "")
                                      for s in foreign],
                "total": audit.get("total")}

    problems: list[str] = []
    stage = None
    if not want_sid:
        problems.append("缺少登记的会话 id，无法确认自有会话是否在用")
        stage = "session_not_active"
    elif want_sid not in active_ids:
        problems.append(f"自有会话 {want_sid!r} 不在活动会话列表中（可能已被关闭或替换）")
        stage = "session_not_active"
    if foreign:
        problems.append(f"存在 {len(foreign)} 个外部活动会话："
                        f"{[str((s or {}).get('sessionId') or '') for s in foreign]}")
        stage = stage or "session_conflict"
    return {"ok": not problems, "stage": stage, "problems": problems,
            "evidence": evidence}


def identity_problems(meta: Any, expected: dict | None) -> list[str]:
    """用编辑器权威信息核对身份（任务书 06 R4 整改 1）。

    与 R3 的差别：**缺失字段不再跳过**。R3 只在"两边都有值"时比对，
    于是替身返回 ``meta={}`` 或缺少 pageUuid 时会被判为无问题并放行。
    现在要求：
      1. meta 必须是对象且**四个身份字段齐全**（缺一个即"身份不可核实"）；
      2. 每个字段必须与创建结果一致；
      3. expected 侧同样必须有值（否则无法核对）。
    """
    if not expected:
        return ["缺少创建时记录的预期身份，无法核对现场"]
    if not isinstance(meta, dict) or not meta:
        return ["现场身份缺失（读取未返回 identity），不得以缓存或请求值替代"]
    problems: list[str] = []
    missing = [k for k in IDENTITY_FIELDS if not str(meta.get(k) or "")]
    if missing:
        problems.append(f"现场身份不完整，缺少 {missing}（不得用缓存/请求值补齐）")
    for key in IDENTITY_FIELDS:
        got = str(meta.get(key) or "")
        want = str(expected.get(key) or "")
        if not want:
            problems.append(f"预期身份缺少 {key}，无法核对")
            continue
        if got and got != want:
            problems.append(f"{key}: 期望 {want!r} 实际 {got!r}")
    return problems


def verify_live_identity(source: Any, expected: dict | None, ctx: Any = None) -> dict:
    """注入前与补丁前**共用**的身份检查（任务书 06 R4 整改 1）。

    R4 要求把这项检查放在真实写路径上，并同时核对：
      1. 本进程登记的会话 id 与 toolkit 实际会话一致（``expected.sessionId``）；
     2. 编辑器接口取到的当前工程 UUID 与预期一致（``current_project_uuid``）；
     3. 上下文 meta 的四项身份齐全且一致（缺失不得用缓存补齐）；
     4. 注册表排除项可确认（不可读/不可解析即阻断，由调用方按 ``registryOk`` 处理）。

    返回 ``{"ok": bool, "problems": [...], "source": {...}}``。
    """
    problems: list[str] = []
    evidence: dict = {}

    # ① 会话：登记值 vs toolkit 实际绑定值
    want_sid = str((expected or {}).get("sessionId") or "")
    have_sid = ""
    fn = getattr(source, "session_id", None)
    if callable(fn):
        try:
            have_sid = str(fn() or "")
        except Exception:  # noqa: BLE001
            have_sid = ""
    evidence["sessionId"] = {"expected": want_sid, "actual": have_sid}
    if not want_sid:
        problems.append("缺少登记的会话 id，无法确认所有权")
    elif not have_sid:
        problems.append("无法取得 toolkit 实际会话 id")
    elif have_sid != want_sid:
        problems.append(f"sessionId: 期望 {want_sid!r} 实际 {have_sid!r}")

    # ② 现场工程 UUID：走编辑器接口，独立于请求参数与缓存
    proj_fn = getattr(source, "current_project_uuid", None)
    live_proj = None
    if callable(proj_fn):
        try:
            live_proj = proj_fn()
        except Exception as exc:  # noqa: BLE001
            problems.append(f"读取当前工程 UUID 失败: {type(exc).__name__}: {exc}")
    evidence["projectId"] = {"expected": (expected or {}).get("projectId"),
                             "actual": live_proj}
    if not live_proj:
        problems.append("编辑器未返回当前工程 UUID（身份不可核实）")
    elif expected and str(live_proj) != str(expected.get("projectId") or ""):
        problems.append(f"projectId: 期望 {expected.get('projectId')!r} 实际 {live_proj!r}")

    # ③ 上下文 meta 的四项身份
    meta = None
    if isinstance(ctx, dict):
        meta = ctx.get("meta")
    elif ctx is not None:
        meta = ctx
    evidence["meta"] = meta
    problems.extend(identity_problems(meta, expected))

    # ④ 动态会话盘点（任务书 06 R5 整改）：注入前与补丁前都要重新盘点，
    #    因为建图/推理期间用户可能新开编辑器。盘点由调用方以回调注入，
    #    这样同一份逻辑既可用于真实 SessionScope，也可用于替身。
    audit_fn = getattr(source, "session_audit", None)
    if callable(audit_fn):
        try:
            audit = audit_fn()
        except Exception as exc:  # noqa: BLE001
            audit = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        sa = session_audit_problems(audit, expected)
        evidence["sessionAudit"] = sa["evidence"]
        evidence["sessionAuditStage"] = sa["stage"]
        problems.extend(sa["problems"])
        stage = sa["stage"] if not sa["ok"] else None
    else:
        # 未提供盘点回调 = 无法确认冲突 -> 视为不可核实
        problems.append("未提供动态会话盘点回调，无法确认是否存在会话冲突")
        evidence["sessionAudit"] = None
        evidence["sessionAuditStage"] = "session_audit_unavailable"
        stage = "session_audit_unavailable"

    return {"ok": not problems, "problems": problems, "source": evidence,
            "stage": stage}


def _rebuild_and_verify_plan(ops: list[dict], targets: list[dict],
                             ctx: dict) -> list[str]:
    """用**新鲜上下文**与**严格策略**重建计划并逐项核对（任务书 06 R3 整改 2）。

    只比较「op.value ↔ target.expectedValue」「op.to ↔ target.supplyNet」是
    不够的：把两边同时改成 5.1k 或 VBUS 就能通过。这里把传入的 operations
    还原成提案，在 fresh ctx 上重新走一遍 `gate_plan(..., strict=True)`，
    再用重建出的 operation / semanticTarget 与传入值逐字段比对。
    """
    problems: list[str] = []
    if not isinstance(ops, list) or not isinstance(targets, list):
        return ["操作或语义目标不是列表"]
    if len(ops) != len(targets):
        return [f"操作数({len(ops)}) != 目标数({len(targets)})"]

    proposals: list[dict] = []
    for i, op in enumerate(ops):
        if not isinstance(op, dict):
            problems.append(f"[{i}] 操作不是对象")
            continue
        proposals.append({
            "op": op.get("op"), "at": op.get("at"), "net": op.get("net"),
            "to": op.get("to"), "value": op.get("value"),
            "findingId": f"__rebuild_{i}__",
        })
    if problems:
        return problems

    rebuilt = gate_plan(proposals, ContextView(ctx or {}),
                        allow_write=True, strict=True)
    if rebuilt.get("acceptedCount") != len(ops):
        reasons = [r.get("reason") for r in (rebuilt.get("rejected") or [])]
        problems.append(f"严格策略重建未放行全部操作（accepted={rebuilt.get('acceptedCount')}"
                        f"/{len(ops)}）：{reasons}")
        return problems

    r_ops = rebuilt.get("operations") or []
    r_tgts = rebuilt.get("semanticTargets") or []
    for i in range(len(ops)):
        ro, rt = r_ops[i], r_tgts[i]
        op, tgt = ops[i], targets[i]
        for k in ("op", "at", "net", "to", "value"):
            if str(ro.get(k) or "") != str(op.get(k) or ""):
                problems.append(f"[{i}] 操作字段 {k} 与严格重建不一致："
                                f"传入 {op.get(k)!r} / 重建 {ro.get(k)!r}")
        for k in ("targetId", "category", "net", "supplyNet", "groundNet",
                  "expectedValue"):
            if str(rt.get(k) or "") != str(tgt.get(k) or ""):
                problems.append(f"[{i}] 语义目标字段 {k} 与严格重建不一致："
                                f"传入 {tgt.get(k)!r} / 重建 {rt.get(k)!r}")
    return problems


def _verify_plan_binding(ops: list[dict], targets: list[dict], ctx: dict) -> list[str]:
    """最终写入前，逐项核实「操作 ↔ 对象 ↔ 允许参数 ↔ 目标」的绑定。

    任务书 06 R2 整改 4。首轮只比较数量，因此：
      - 把语义目标的 net 改成 GND（与批准计划等长）→ 仍写入；
      - 把操作换成 set_param → 仍写入。
    这里在真正调用写接口之前，用**现场上下文**重新推导每个操作应得的目标，
    与传入目标逐字段比对；任何不一致都返回问题列表，调用方零写入。
    """
    problems: list[str] = []
    if not isinstance(ops, list) or not isinstance(targets, list):
        return ["操作或目标不是列表"]
    if len(ops) != len(targets):
        return [f"操作数({len(ops)}) != 目标数({len(targets)})"]

    view = ContextView(ctx or {})
    for i, (op, tgt) in enumerate(zip(ops, targets)):
        if not isinstance(op, dict):
            problems.append(f"[{i}] 操作不是对象")
            continue
        kind = op.get("op")
        if kind not in _ALLOWED_WRITE_OPS:
            problems.append(f"[{i}] 操作 {kind!r} 不在允许写入集合 {list(_ALLOWED_WRITE_OPS)}")
            continue
        at = str(op.get("at") or "").strip()
        if "." not in at:
            problems.append(f"[{i}] 操作缺合法锚点 at={at!r}")
            continue
        des, pin = at.split(".", 1)
        anchor_net = view.pin_net(des, pin)
        if anchor_net is None:
            problems.append(f"[{i}] 锚点 {at} 在现场不存在或无网络")
            continue
        declared_net = str(op.get("net") or "").strip() or anchor_net
        if declared_net != anchor_net:
            problems.append(f"[{i}] 操作目标网 {declared_net!r} 与锚点实际网络 "
                            f"{anchor_net!r} 不一致")
            continue
        # 目标必须与操作指向同一网络、同一类别
        t_net = str(tgt.get("net") or "").strip()
        t_cat = str(tgt.get("category") or "").strip()
        expect_cat = "missing_pullup" if kind == "add_pullup" else "missing_decoupling"
        if t_cat != expect_cat:
            problems.append(f"[{i}] 目标类别 {t_cat!r} 与操作 {kind!r} 不匹配（应为 {expect_cat}）")
        if t_net != declared_net:
            problems.append(f"[{i}] 目标网 {t_net!r} 与操作目标网 {declared_net!r} 不一致")
        # 对端网络必须与操作的 to 一致
        other = str(op.get("to") or "").strip()
        t_other = str(tgt.get("supplyNet") or tgt.get("groundNet") or "").strip()
        if other and t_other and other != t_other:
            problems.append(f"[{i}] 操作对端 {other!r} 与目标对端 {t_other!r} 不一致")
        # 值必须与目标的期望值一致（若目标声明了 expectedValue）
        exp_val = tgt.get("expectedValue")
        if exp_val is not None and str(op.get("value")) != str(exp_val):
            problems.append(f"[{i}] 操作值 {op.get('value')!r} 与目标期望值 {exp_val!r} 不一致")
    return problems


# ------------------------------------------------------------------ 提示词

SYSTEM_PROMPT = """你是 LCE-SpecGuard 的电路审查 Agent。你只能通过下列工具行动，每轮只输出一个 JSON 对象。

可用工具：
{tools}

输出格式（严格遵守，不要输出任何其它文字或代码围栏）：
{{"thought": "你的推理，一句话", "tool": "工具名", "args": {{...}}}}

审查规则（项目通用口径，与具体电路无关）：
- 开漏/总线类网络缺上拉：该网络上必须存在电阻，一端接该网、另一端接电源网，阻值落在 1k~10k。
  只看引脚数量或凭网络名猜测就断言缺失，属于误报。
- IC 电源网络缺去耦：该网络上要有容值 10nF~1uF 且另一端接 GND 的电容。区间外的 bulk 电容不计入。
- 电容耐压：项目筛查阈值 = 网络标称电压 × 1.5。比较时用未四舍五入的数值。
- 电源入口网络应有 ≥1uF 滤波电容到 GND；入口滤波与 IC 就近去耦是两项独立检查。
- 悬空引脚先核对是否属于未用脚；电源/地/启动类引脚悬空才算问题。
- 报任何缺陷前，必须先用 get_net_evidence 或 get_pin_evidence 取得证据；没有证据不要报。

本轮你**只能**提出 add_pullup 和 add_decoupling 两种修复。其它问题只写进 findings，不要提议修改。
证据不足、无法安全修复的问题，说明为什么不能改。
全部审查完成后调用 finalize。

工作方式（避免空转）：
1. 先用 read_context 看有哪些网络。
2. 逐个核对**还没查过**的网络，一次一个：get_net_evidence(net=...)。
   不要重复查询同一个网络；已经查过的直接使用已知结果。
3. 判断依据必须来自工具返回的成员清单，不能凭网络名猜测。
   - 上拉：看该网络成员里有没有电阻位号，以及该电阻另一端是否接电源网。
   - 去耦：看该网络成员里有没有落在筛查区间的电容，以及它另一端是否接 GND。
   - 这两项都要**实际成员清单**支撑；成员清单里找不到证据的，不要报。
4. 判定为「缺上拉」或「缺去耦」时，调用 propose_fix 提出修复，并在 args 里写明
   op / at（位号.引脚）/ net / to / value / findingId / evidence。
   evidence 必须引用你实际看到的成员清单内容。
5. 查过若干网络、已有足够证据后调用 finalize。finalize 的 findings 里写你**确证**的问题；
   没发现问题就返回空数组并说明未发现缺陷。

finalize 的写法（findings 必须放在 args 里）：
{{"thought":"审查完成","tool":"finalize","args":{{"findings":[],"summary":"..."}}}}"""


def build_tools_text() -> str:
    lines = []
    for name, spec in TOOL_SPECS.items():
        args = ", ".join(f"{k}={v}" for k, v in (spec.get("args") or {}).items()) or "无参数"
        lines.append(f"- {name}: {spec['desc']}  参数: {args}")
    return "\n".join(lines)


def build_user_prompt(source: Any, instruction: str) -> str:
    ctx = source.read_context()
    facts = build_net_fact_summary(source)
    return f"""用户指令：{instruction}

当前电路摘要：
{json.dumps(ctx, ensure_ascii=False, indent=1)}

逐网事实摘要（程序统计，不含任何结论或缺陷判定）：
{facts}

请开始审查。上面只给事实，是否构成缺陷需要你自己依据工具证据判断；
尚未核对的网络列在「未审」里，建议优先检查它们。"""


def build_net_fact_summary(source: Any) -> str:
    """生成**通用**的逐网事实摘要与未审覆盖列表（任务书 06 R2 复验节）。

    只陈述客观事实：网络成员数、成员位号、两端跨接的容值/阻值、是否有 IC 负载。
    **不写任何"缺/不足/应加"之类的结论**，也不指出哪个网有问题——
    判断与选动作仍由模型自己完成。
    """
    try:
        view = source.view
    except Exception:  # noqa: BLE001
        return "（无法生成事实摘要）"
    lines: list[str] = []
    for net in sorted(view.nets):
        members = view.net_members(net)
        des = view.net_designators(net)
        caps = view.all_caps_on(net)
        res = []
        for d in des:
            comp = view.components.get(d) or {}
            if not (comp.get("pins") or []):
                continue
            val = (comp.get("otherProperty") or {}).get("Value") or comp.get("value")
            fp = str(comp.get("footprint") or "").upper()
            if fp.startswith("R") and val:
                other = [p.get("net") for p in comp.get("pins") or []
                         if p.get("net") and p.get("net") != net]
                res.append(f"{d}={val}→{other[0] if other else '?'}")
        cap_txt = "、".join(f"{c['designator']}={c.get('value')}" for c in caps) or "无"
        res_txt = "、".join(res) or "无"
        lines.append(f"- {net}: 成员 {len(members)} 个（{', '.join(members[:8])}"
                     f"{'…' if len(members) > 8 else ''}）；电容: {cap_txt}；"
                     f"电阻: {res_txt}")
    return "\n".join(lines)


# ------------------------------------------------------------------ 循环

class AgentLoop:
    """有限轮工具决策循环。"""

    def __init__(self, source: Any, client: Any, *, max_rounds: int = 8,
                 total_timeout_s: float = 600.0,
                 logger: Callable[[str], None] | None = None,
                 instruction: str = "检查这张原理图，修复有充分依据的问题，"
                                     "保留原有连接，解释其他问题为什么不能改。") -> None:
        self.source = source
        self.client = client
        self.max_rounds = max(1, int(max_rounds))
        self.total_timeout_s = float(total_timeout_s)
        self.log = logger or (lambda _m: None)
        self.instruction = instruction
        self.rounds: list[Round] = []
        self.messages: list[dict] = []
        self.findings: list[dict] = []
        self.proposals: list[dict] = []
        self.gate_decisions: list[dict] = []
        self.execution: dict | None = None
        self.finalized = False
        self.abort_reason: str = ""
        self.summary_text: str = ""
        self._written_signatures: set[str] = set()
        self._write_records: list[dict] = []
        self._stop_writing: bool = False
        self._stop_reason: str = ""
        # 任务书 06 R3 整改 2：本轮实际取到的证据台账（对象 + 现场指纹绑定）
        self._evidence: list[dict] = []

    # ------------------------------------------------------------ 去重签名
    def _repair_signature(self, proposal: dict) -> str:
        """按**实际修复目标**生成去重签名（任务书 06 R2 整改 3）。

        组成：工程 UUID + 图页 + 操作类型 + 实际目标网（由锚点解析）+
        对端网 + 规范化参数值。
        刻意**不含** findingId / evidence / thought —— 这些是解释文字，
        改它们不应让同一个修复再写一次。
        参数做单位归一：4.7k≡4700Ω、100nF≡0.1uF。
        """
        from .evidence_gate import parse_farads_uf, parse_ohms

        op = str(proposal.get("op") or "")
        at = str(proposal.get("at") or "").strip()
        net = str(proposal.get("net") or "").strip()
        try:
            view = self.source.view
        except Exception:  # noqa: BLE001
            view = None
        # 目标网以锚点实际网络为准（同网等效锚点视为同一目标）
        if view is not None and "." in at:
            des, pin = at.split(".", 1)
            actual = view.pin_net(des, pin)
            if actual:
                net = actual
        other = str(proposal.get("to") or "").strip()
        val_raw = proposal.get("value")
        if op == "add_pullup":
            ohms = parse_ohms(val_raw)
            val = f"{ohms:.1f}ohm" if ohms is not None else str(val_raw)
        elif op == "add_decoupling":
            uf = parse_farads_uf(val_raw)
            val = f"{uf:.9f}uF" if uf is not None else str(val_raw)
        else:
            val = str(val_raw)
        ident = ""
        try:
            ident = f"{getattr(self.source, 'tk', None) and getattr(self.source.tk, 'project_id', '')}"
            if isinstance(self.source, LiveSource):
                ident = (f"{getattr(self.source.tk, 'project_id', '')}"
                         f"|{getattr(self.source.tk, 'schematic_name', '')}"
                         f"|{getattr(self.source.tk, 'page_name', '')}")
        except Exception:  # noqa: BLE001
            ident = ""
        return f"{ident}|{op}|{net}|{other}|{val}"

    # ------------------------------------------------------------ 证据绑定
    def _context_fingerprint(self) -> str:
        """当前现场指纹，用于判断证据是否过期。"""
        fn = getattr(self.source, "context_fingerprint", None)
        if callable(fn):
            try:
                return str(fn())
            except Exception:  # noqa: BLE001
                pass
        snap = getattr(self.source, "snapshot", None)
        if isinstance(snap, dict):
            return _fingerprint(snap)
        try:
            return _fingerprint(self.source.read_context())
        except Exception:  # noqa: BLE001
            return ""

    def _evidence_problem(self, args: dict) -> str | None:
        """任务书 06 R3 整改 2：提案必须引用本轮实际取得且匹配对象的有效证据。

        程序维护证据台账（对象 + 现场指纹）：缺少、编造（本轮没查过该对象）
        或过期（现场指纹已变）都被拒绝。固定脚本也走同一规则，无豁免。
        """
        ev = args.get("evidence")
        if not isinstance(ev, str) or not ev.strip():
            return "提案缺少 evidence 字段：必须引用本轮实际取得的网络或引脚证据"
        at = str(args.get("at") or "").strip()
        designator = at.split(".")[0] if "." in at else ""
        net = str(args.get("net") or "").strip()
        if not net and "." in at:
            try:
                net = self.source.view.pin_net(*at.split(".", 1)) or ""
            except Exception:  # noqa: BLE001
                net = ""
        if not net and not designator:
            return "提案缺少对象（net 或 at），无法核对证据匹配"
        cur = self._context_fingerprint()
        matched = None
        for rec in reversed(self._evidence):
            if rec.get("fingerprint") != cur:
                continue
            if (rec.get("kind") == "net" and net and rec.get("object") == net) or \
               (rec.get("kind") == "pin" and designator and rec.get("object") == designator):
                matched = rec
                break
        if matched is None:
            return (f"未找到本轮取得的匹配证据（目标 net={net!r} / 位号={designator!r}）："
                    f"缺少、编造或已过期的证据不能作为写入依据；"
                    f"请先调用 get_net_evidence / get_pin_evidence 重新取证")
        low = ev.lower()
        tokens = [t.lower() for t in (matched.get("tokens") or [])]
        if tokens and not any(tok in low for tok in tokens):
            return (f"evidence 文字未引用本轮实测证据内容（对象 {matched.get('object')!r}）："
                    f"不得编造依据")
        return None

    # ------------------------------------------------------------ 运行
    def run(self) -> dict:
        started = time.time()
        self.messages = [
            {"role": "system", "content": SYSTEM_PROMPT.format(tools=build_tools_text())},
            {"role": "user", "content": build_user_prompt(self.source, self.instruction)},
        ]
        last_sig: tuple | None = None
        repeats = 0
        sig_history: list[tuple] = []

        for i in range(self.max_rounds):
            if time.time() - started > self.total_timeout_s:
                self.abort_reason = f"总超时 {self.total_timeout_s:.0f}s 用尽（第 {i + 1} 轮前）"
                self.log(f"  [abort] {self.abort_reason}")
                break

            rnd = Round(index=i, startedAt=time.time())
            self.rounds.append(rnd)
            try:
                reply = self.client.chat(self.messages, label=f"round_{i + 1}")
            except Exception as exc:  # noqa: BLE001
                rnd.error = f"模型调用失败: {type(exc).__name__}: {exc}"
                rnd.elapsedMs = int((time.time() - rnd.startedAt) * 1000)
                self.abort_reason = rnd.error
                self.log(f"  [abort] {rnd.error}")
                break

            rnd.elapsedMs = int((time.time() - rnd.startedAt) * 1000)
            rnd.raw = reply.get("content") or ""
            parsed, err = _parse_action(rnd.raw)
            rnd.parseOk = parsed is not None
            if parsed is None:
                rnd.error = err
                # 依据通用校验反馈做有限次修正（保留每次轨迹）
                self.messages.append({"role": "assistant", "content": rnd.raw[:2000]})
                self.messages.append({"role": "user", "content":
                    f"你的输出不是合法的动作 JSON（{err}）。"
                    f"请只输出一个 JSON 对象，形如 "
                    f'{{"thought":"...","tool":"get_net_evidence","args":{{"net":"<网络名>"}}}}。'
                    f"可用工具：{sorted(TOOL_SPECS)}。"})
                self.log(f"  [round {i + 1}] 解析失败: {err}")
                continue

            rnd.parsed = parsed
            rnd.tool = str(parsed.get("tool") or "").strip()
            rnd.args = parsed.get("args") or {}
            thought = str(parsed.get("thought") or "")
            self.log(f"  [round {i + 1}] tool={rnd.tool} args={_brief(rnd.args)}")

            # 循环检测：同一 tool+args 连续重复
            sig = (rnd.tool, json.dumps(rnd.args, sort_keys=True, ensure_ascii=False))
            if sig == last_sig:
                repeats += 1
            else:
                repeats = 0
                last_sig = sig
            if repeats >= MAX_REPEAT:
                rnd.error = f"检测到重复请求（{rnd.tool} 连续 {repeats + 1} 次），判定为循环"
                self.abort_reason = rnd.error
                self.log(f"  [abort] {rnd.error}")
                break

            # 周期检测：A→B→A→B 交替振荡（只看只读类工具，propose/finalize 不算）
            if rnd.tool in ("get_net_evidence", "get_pin_evidence", "read_context"):
                sig_history.append(sig)
                if _is_cycling(sig_history):
                    rnd.error = f"检测到请求振荡（{rnd.tool} 在少数网络间反复查询），判定为循环"
                    self.abort_reason = rnd.error
                    self.log(f"  [abort] {rnd.error}")
                    break
            else:
                sig_history.clear()

            result, stop = self._dispatch(rnd.tool, rnd.args, parsed)
            rnd.result = result
            self.messages.append({"role": "assistant", "content": rnd.raw[:2000]})
            remaining = self.max_rounds - (i + 1)
            hint = ("这是最后一轮，必须调用 finalize 给出结论。"
                    if remaining <= 1 else
                    f"还剩 {remaining} 轮；请优先核对尚未查过的网络，不要重复查询同一网络。")
            self.messages.append({"role": "user", "content":
                f"工具 {rnd.tool} 的真实返回：\n"
                f"{json.dumps(result, ensure_ascii=False, default=str)[:6000]}\n\n"
                f"{hint}\n"
                f"若已有足够证据，立即调用 finalize 并给出 findings。"})
            if stop:
                self.finalized = True
                break
        else:
            self.abort_reason = f"达到轮次上限 {self.max_rounds} 轮仍未 finalize"

        elapsed = int((time.time() - started) * 1000)
        return self.report(elapsedMs=elapsed)

    # ------------------------------------------------------------ 分派
    def _dispatch(self, tool: str, args: dict,
                  parsed: dict | None = None) -> tuple[Any, bool]:
        if tool == "read_context":
            return self.source.read_context(), False
        if tool == "get_net_evidence":
            net = str(args.get("net") or "")
            res = self.source.get_net_evidence(net)
            if isinstance(res, dict) and res.get("ok"):
                tokens = [net] + [str(x) for x in (res.get("pins") or [])] + \
                         [str(x) for x in (res.get("designators") or [])]
                self._evidence.append({"kind": "net", "object": net,
                                       "fingerprint": self._context_fingerprint(),
                                       "round": len(self.rounds),
                                       "tokens": [t for t in tokens if t]})
            return res, False
        if tool == "get_pin_evidence":
            designator = str(args.get("designator") or "")
            res = self.source.get_pin_evidence(designator)
            if isinstance(res, dict) and res.get("ok"):
                tokens = [designator]
                for p in res.get("pins") or []:
                    if isinstance(p, dict) and p.get("net"):
                        tokens.append(str(p["net"]))
                self._evidence.append({"kind": "pin", "object": designator,
                                       "fingerprint": self._context_fingerprint(),
                                       "round": len(self.rounds),
                                       "tokens": [t for t in tokens if t]})
            return res, False
        if tool == "propose_fix":
            return self._handle_propose(args), False
        if tool == "finalize":
            # 容错：小模型常把 findings/summary 写在顶层而不是 args 里。
            # 这里只做「读取模型实际写出的内容」，不补造任何发现。
            merged = dict(parsed or {})
            merged.update(args or {})
            self.findings = list(merged.get("findings") or [])
            self.summary_text = str(merged.get("summary") or "")
            self.finalizeArgsRepaired = bool(
                parsed and "findings" in parsed and "findings" not in (args or {}))
            return {"ok": True, "finalized": True,
                    "findingCount": len(self.findings),
                    "argsRepaired": getattr(self, "finalizeArgsRepaired", False),
                    "note": "最终事实以程序核定为准，模型自述单列"}, True
        return {"ok": False, "error": f"未知工具 {tool!r}", "available": sorted(TOOL_SPECS)}, False

    def _handle_propose(self, args: dict) -> dict:
        """提案 -> 闸门复核 -> （放行且授权时）受控执行 -> 真实结果回传。"""
        # 任务书 06 R2 整改 3：去重按**实际修复目标**判定，不按解释文字。
        # 首轮只比对原始 args 的 JSON，改掉 findingId/evidence 就能再写一次。
        # 现在用「工程+页+操作类型+实际目标网+对端网+规范化的参数值」做签名，
        # 覆盖：同网不同锚点、阻容单位等价、不同理由文字。
        if self._stop_writing:
            return {"ok": False, "stage": "stopped",
                    "reason": f"已停止写入：{self._stop_reason}",
                    "note": "恢复状态不明或整体失败后不再接受新的写入提案"}

        target_sig = self._repair_signature(args)
        if target_sig in self._written_signatures:
            return {"ok": False, "stage": "duplicate",
                    "reason": "同一修复目标已提交过一次，禁止重复写入"
                              "（按工程/页/目标网/对端网/规范化参数判定，"
                              "与 findingId、evidence 文字无关）",
                    "repairSignature": target_sig,
                    "note": "重复提案未被执行；请基于已返回的结果决定下一步"}

        # 任务书 06 R3 整改 2：提案必须引用本轮实际取得且匹配对象的有效证据
        ev_problem = self._evidence_problem(args)
        if ev_problem:
            return {"ok": False, "stage": "evidence", "reason": ev_problem,
                    "note": "该写入未被执行（证据缺失/编造/过期）"}

        view = (self.source.view if isinstance(self.source, LiveSource)
                else self.source.view)
        plan = gate_plan([args], view, allow_write=bool(
            getattr(self.source, "allow_write", False)))
        self.proposals.append(args)
        self.gate_decisions.append(plan)
        if not plan.get("accepted"):
            rej = (plan.get("rejected") or [{}])[0]
            return {"ok": False, "stage": "gate",
                    "reason": rej.get("reason"),
                    "classification": classify_unsupported(args),
                    "checks": rej.get("checks") or [],
                    "note": "该写入未被执行"}
        accepted = plan["accepted"][0]
        exec_result = self.source.execute_plan(plan)
        self.execution = exec_result
        if exec_result.get("executed"):
            self._written_signatures.add(target_sig)
            # 写入后现场已变：旧证据失效，下一步必须重新取证
            self._evidence.clear()
            self._write_records.append({
                "signature": target_sig,
                "proposal": args,
                "transactionId": exec_result.get("transactionId"),
                "status": exec_result.get("status"),
                "ok": exec_result.get("ok"),
            })
        if exec_result.get("stopWriting"):
            self._stop_writing = True
            self._stop_reason = (exec_result.get("reason")
                                 or f"状态={exec_result.get('status')} "
                                    f"语义={((exec_result.get('verification') or {}).get('semanticRepairVerified'))} "
                                    f"回滚={((exec_result.get('rollback') or {}).get('verified'))}")
        return {"ok": bool(exec_result.get("ok")),
                "stage": "executed",
                "gate": {"allowed": True, "binding": accepted.get("binding"),
                         "checks": accepted.get("checks")},
                "execution": exec_result,
                "note": "上述执行/复验/回滚字段来自程序实测，不是模型判断"}

    # ------------------------------------------------------------ 报告
    def report(self, *, elapsedMs: int = 0) -> dict:
        return {
            "instruction": self.instruction,
            "sourceKind": getattr(self.source, "kind", "unknown"),
            "maxRounds": self.max_rounds,
            "roundsUsed": len(self.rounds),
            "finalized": self.finalized,
            "abortReason": self.abort_reason,
            "elapsedMs": elapsedMs,
            "rounds": [r.as_dict() for r in self.rounds],
            "toolCallCount": sum(1 for r in self.rounds if r.tool),
            "distinctTools": sorted({r.tool for r in self.rounds if r.tool}),
            "findings": self.findings,
            "findingCount": len(self.findings),
            "proposals": self.proposals,
            "gateDecisions": self.gate_decisions,
            "execution": self.execution,
            "modelSummary": self.summary_text,
            "factSource": "program",  # 执行/复验/回滚事实全部取自程序返回值
        }


# ------------------------------------------------------------------ 解析

def _parse_action(text: str) -> tuple[dict | None, str]:
    """从模型输出里抠出一个动作对象；失败返回 (None, 原因)。"""
    if not text or not text.strip():
        return None, "空输出"
    t = text.strip()
    # 去代码围栏
    if t.startswith("```"):
        t = "\n".join(line for line in t.splitlines() if not line.strip().startswith("```")).strip()
    try:
        obj = json.loads(t)
    except json.JSONDecodeError:
        obj = _first_json_object(t)
        if obj is None:
            return None, "不是合法 JSON"
    if not isinstance(obj, dict):
        return None, "顶层不是对象"
    if "tool" not in obj:
        return None, "缺少 tool 字段"
    if not isinstance(obj.get("args", {}), dict):
        return None, "args 不是对象"
    return obj, ""


def _first_json_object(text: str) -> dict | None:
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    obj = json.loads(text[start:i + 1])
                    return obj if isinstance(obj, dict) else None
                except json.JSONDecodeError:
                    return None
    return None


def _brief(args: dict, limit: int = 160) -> str:
    try:
        s = json.dumps(args, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        s = str(args)
    return s if len(s) <= limit else s[:limit] + "…"


def _is_cycling(history: list[tuple]) -> bool:
    """判断最近的动作是否在少数几个请求间来回振荡。

    判据：窗口内不同请求签名 ≤ 2 且总次数 ≥ 4，即 A→B→A→B 或 A→A→B→B 型。
    只用于只读工具——提案与 finalize 会清空历史，避免把「多网络依次核对」误判。
    """
    if len(history) < 4:
        return False
    window = history[-CYCLE_WINDOW:]
    return len(set(window)) <= 2 and len(window) >= 4
