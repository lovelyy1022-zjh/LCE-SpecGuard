# -*- coding: utf-8 -*-
"""原理图原子补丁执行器（Snapshot & Rollback）。

设计目标
    让大模型可以用**声明式操作列表**下发修复，而不必自己编排「搜库 -> 取引脚坐标 ->
    画引线 -> 放符号 -> 等屏障 -> 复验」这串容易出错的底层调用。

失败语义（任务书 03 事务化升级）
    任一阶段失败（含复验/ERC/网表异常）-> 停止后续操作 -> 只撤销本次事务拥有权内的修改
    -> 独立回读与基线比较：一致才 ROLLED_BACK，无法确认一律 MANUAL_REVIEW 并隔离该工程。
    返回统一事务结构（含原始失败与恢复两阶段错误），不再靠抛异常表达回滚结果。
    PatchFailed 类保留仅为兼容旧导入，apply() 本身不再抛它。

三种执行模式
    dry_run=True              只做前置解析（搜库、取引脚坐标），不写任何图元
    rollback_after_verify=True 执行 -> 屏障 -> ERC -> 自动回滚 -> 再 ERC（取证/演示用）
    默认                       执行 -> 屏障 -> ERC + PCB 导入 -> 保留改动

支持的操作
    set_param        改器件参数（阻值/容值/耐压）
    add_wire         加导线
    add_net_label    加网络标签
    add_net_flag     加网络符号（电源/地）
    add_pullup       引脚外延引线 + 上拉电阻到指定电源网络（复合操作）
    add_decoupling   在电源引脚与地之间加去耦电容（复合操作）
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .semantic_verification import VERIFIER_VERSION, verify_semantic_targets
from .snapshot import SnapshotUnavailable, diff_baselines, netlist_rows, normalize_baseline
from .transaction import TransactionRecord, blocking_transactions
from .verification import check_expected_changes, check_netlist, parse_erc

# ------------------------------------------------------------------ 数据结构

@dataclass
class PatchOpResult:
    """单条操作的执行结果。"""

    index: int
    op: str
    ok: bool
    detail: Any = None
    error: str | None = None
    created: dict = field(default_factory=dict)   # 供回滚使用

    def as_dict(self) -> dict:
        d = {"index": self.index, "op": self.op, "ok": self.ok}
        if self.detail is not None:
            d["detail"] = self.detail
        if self.error:
            d["error"] = self.error
        return d


class PatchError(RuntimeError):
    """补丁定义非法（不是执行失败）。"""


class PatchFailed(RuntimeError):
    """补丁执行失败，且已完成自动回滚。"""

    def __init__(self, message: str, *, failed_op: PatchOpResult | None = None,
                 rolled_back: dict | None = None, results: list[PatchOpResult] | None = None) -> None:
        super().__init__(message)
        self.failed_op = failed_op
        self.rolled_back = rolled_back or {}
        self.results = results or []


# ------------------------------------------------------------------ 快照

@dataclass
class Snapshot:
    """补丁执行前的原理图图元 ID 集合，用于精确回滚。"""

    components: dict[str, str] = field(default_factory=dict)   # id -> designator
    net_flags: dict[str, str] = field(default_factory=dict)
    wires: dict[str, dict] = field(default_factory=dict)   # id -> {net, line}
    attributes: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: dict) -> "Snapshot":
        return cls(
            components={c["id"]: c.get("designator", "") for c in raw.get("components", [])},
            net_flags={f["id"]: f.get("name", "") for f in raw.get("netFlags", [])},
            wires={w["id"]: {"net": w.get("net", ""), "line": w.get("line") or []}
                   for w in raw.get("wires", [])},
            # 只把**网络标签**算进回滚目标。器件自带的 Designator/Value/Symbol 等属性
            # 虽然也是 Attribute 图元，但绝不能当网络标签删——删了会把器件属性掏空。
            attributes={a["id"]: a.get("value", "")
                        for a in raw.get("attributes", [])
                        if a.get("key") in ("Net", "NET", "Net Label")},
        )

    def new_ids(self, after: dict) -> dict:
        """对比执行后的快照，返回本次**新增**的图元 ID（即回滚目标）。"""
        return {
            "components": [c["id"] for c in after.get("components", [])
                           if c["id"] not in self.components],
            "netFlags": [f["id"] for f in after.get("netFlags", [])
                         if f["id"] not in self.net_flags],
            "wires": [w["id"] for w in after.get("wires", [])
                      if w["id"] not in self.wires],
            "attributes": [a["id"] for a in after.get("attributes", [])
                           if a.get("key") in ("Net", "NET", "Net Label")
                           and a["id"] not in self.attributes],
        }


# ------------------------------------------------------------------ 执行器

class PatchExecutor:
    """把声明式操作翻译成一串 toolkit 调用，并保证原子性。

    只依赖注入进来的 toolkit 接口，不直接碰 CLI，便于单测与替换。
    """

    #: 操作名 -> 处理器方法名
    OPS = {
        "set_param": "_op_set_param",
        "add_wire": "_op_add_wire",
        "add_net_label": "_op_add_net_label",
        "add_net_flag": "_op_add_net_flag",
        "add_pullup": "_op_add_pullup",
        "add_decoupling": "_op_add_decoupling",
    }

    def __init__(self, toolkit: Any, *, logger: Callable[[str], None] | None = None,
                 store_root: Path | str | None = None) -> None:
        self.tk = toolkit
        self.log = logger or (lambda _msg: None)
        if store_root is None:
            store_root = Path(__file__).resolve().parents[2] / "logs" / "transactions"
        self.store_root = Path(store_root)
        self.results: list[PatchOpResult] = []
        self.created: dict[str, list[str]] = {
            "components": [], "wires": [], "netLabels": [], "netFlags": [],
        }
        # set_param 改的是既有器件的属性，删图元式回滚还原不了它，必须单独记原值。
        # 值为 (原本存在?, 原值)；同属性多次修改只保留首次写入前原值。
        self._modified_props: dict[str, dict[str, tuple[bool, Any]]] = {}
        self._current_baseline: dict | None = None

    # -- 公共入口 --------------------------------------------------
    def apply(self, operations: list[dict], *, dry_run: bool = False,
              rollback_after_verify: bool = False, semantic_targets: list[dict] | None = None) -> dict:
        """事务化入口：执行期间允许本事务写入口（恢复操作），finally 必清除旗标。"""
        try:
            self.tk._tx_active_write = True  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001 - 替身对象不可设属性时静默（拦截由执行器自检负责）
            pass
        try:
            return self._apply_inner(operations, dry_run=dry_run,
                                     rollback_after_verify=rollback_after_verify,
                                     semantic_targets=semantic_targets)
        finally:
            try:
                self.tk._tx_active_write = False  # type: ignore[attr-defined]
            except Exception:  # noqa: BLE001
                pass

    def _apply_inner(self, operations: list[dict], *, dry_run: bool = False,
              rollback_after_verify: bool = False,
              semantic_targets: list[dict] | None = None) -> dict:
        """事务化执行补丁，返回统一事务结构（见 transaction.result_dict）。

        兼容字段：``applied/results/created/erc/netlistAfter/import/rolledBack/
        ercAfterRollback/dryRun`` 仍保留；新增 ``transactionId/status/execution/
        verification/pcb/rollback/manualReviewRequired/errors``。
        执行失败不再抛 PatchFailed，而是走恢复流程并以 ROLLED_BACK/MANUAL_REVIEW
        终态返回（原始错误保留在 errors 中）。仅 operations 本身非法（非列表/空）
        仍抛 PatchError。
        """
        self._reset_tx_state()
        if not isinstance(operations, list) or not operations:
            raise PatchError("operations 必须是非空列表")
        identity = self._identity()
        tx = TransactionRecord(identity, operations, self.store_root)
        out_extra: dict[str, Any] = {}

        # 同工程隔离检查（MANUAL_REVIEW 未解除或疑似中断事务）
        blockers = blocking_transactions(self.store_root, identity)
        if blockers:
            tx.persist()
            tx.execution = {"success": False, "appliedCount": 0}
            tx.add_error("isolation", f"工程存在未完成/待人工事务，拒绝自动写入: {[b.get('transactionId') for b in blockers]}")
            tx.transition("REJECTED")
            tx.manual_review_required = True
            tx.persist()
            return self._unified(tx, out_extra)
        tx.persist()

        # ---- PREFLIGHT（零写入）----
        tx.transition("PREFLIGHT")
        try:
            baseline_read = self.tk.sch_read()
            baseline = normalize_baseline(baseline_read, identity)
        except Exception as exc:  # noqa: BLE001
            tx.add_error("preflight_snapshot", exc)
            tx.execution = {"success": False, "appliedCount": 0}
            tx.transition("REJECTED")
            return self._unified(tx, out_extra)
        self._current_baseline = baseline
        pre = self._preflight(operations, baseline, rollback_after_verify=rollback_after_verify)
        if not pre["passed"]:
            tx.add_error("preflight", "; ".join(pre["errors"]))
            tx.execution = {"success": False, "appliedCount": 0}
            tx.verification = {"preflightPassed": False, "preflightErrors": pre["errors"]}
            tx.save_verification(tx.verification)
            tx.transition("REJECTED")
            return self._unified(tx, out_extra)
        tx.verification = {"preflightPassed": True}

        if dry_run:
            planned = self._dry_run_plan(operations, baseline)
            tx.execution = {"success": False, "appliedCount": 0, "dryRun": True}
            tx.notes.append("dry_run 预演：零写入，不标记为真实提交")
            tx.save_verification({**tx.verification, "dryRunPlanned": planned})
            tx.transition("REJECTED")  # 终态以解除隔离语义；notes 说明为预演而非失败
            out = self._unified(tx, out_extra)
            out["dryRun"] = True
            out["planned"] = planned
            out["snapshotTaken"] = True
            out["notes"] = tx.notes
            return out

        # ---- SNAPSHOTTED（基线落盘 + 写入前身份/指纹复核）----
        tx.transition("SNAPSHOTTED")
        tx.save_baseline(baseline)
        # 基线 ERC（只读）用于区分原有错误与新增错误；取不到只记录不阻断
        baseline_erc = self._safe_erc("baseline_erc")
        try:
            recheck_read = self.tk.sch_read()
            recheck = normalize_baseline(recheck_read, identity)
        except Exception as exc:  # noqa: BLE001
            tx.add_error("prewrite_recheck", exc)
            tx.execution = {"success": False, "appliedCount": 0}
            tx.transition("REJECTED")
            return self._unified(tx, out_extra)
        if recheck.get("fingerprint") != baseline.get("fingerprint") or self._identity() != identity:
            tx.add_error("prewrite_conflict", "首次写入前工程状态与基线不一致（疑似外部修改），拒绝覆盖")
            tx.execution = {"success": False, "appliedCount": 0}
            tx.transition("REJECTED")
            tx.save_diff({"conflict": "fingerprint changed before first write",
                          "before": baseline.get("fingerprint"), "after": recheck.get("fingerprint")})
            return self._unified(tx, out_extra)
        baseline_read = recheck_read
        baseline = recheck
        tx.save_baseline(baseline)

        # ---- APPLYING ----
        tx.transition("APPLYING")
        apply_error = None
        try:
            for i, spec in enumerate(operations):
                name = spec["op"]
                self.log(f"  [patch {i + 1}/{len(operations)}] {name}")
                detail = getattr(self, self.OPS[name])(spec)
                self.results.append(PatchOpResult(i, name, True, detail))
        except Exception as exc:  # noqa: BLE001 - 已写入部分必须进入恢复流程
            apply_error = exc
            failed_idx = len(self.results)
            self.results.append(PatchOpResult(failed_idx, operations[failed_idx]["op"] if failed_idx < len(operations) else "?", False, error=str(exc)))
            tx.add_error("apply", exc)

        # ---- VERIFYING（成功路径）----
        verification = {"preflightPassed": True}
        after_baseline = None
        if apply_error is None:
            tx.transition("VERIFYING")
            verification = self._verify(operations, baseline, baseline_read, baseline_erc, tx,
                                        semantic_targets=semantic_targets, identity=identity)
            tx.save_verification(verification)
            try:
                after_read = self.tk.sch_read()
                after_baseline = normalize_baseline(after_read, identity)
                tx.save_after(after_baseline)
                out_extra["netlistAfter"] = self._netlist_view(after_read)
            except Exception as exc:  # noqa: BLE001
                tx.add_error("netlist_after_snapshot", exc)
                verification.update(netlistReadPassed=False, expectedChangesPassed=None)
                tx.save_verification(verification)
            if not verification.get("passed"):
                apply_error = RuntimeError("复验未通过: " + json.dumps({k: verification.get(k) for k in ("ercState", "netlistReadPassed", "expectedChangesPassed")}, ensure_ascii=False))
                tx.add_error("verify", apply_error)
        tx.verification = verification
        tx.execution = {"success": apply_error is None, "appliedCount": len([r for r in self.results if r.ok])}

        # ---- 成功：VERIFIED → COMMITTED（或演示回滚）----
        if apply_error is None and verification.get("passed"):
            tx.transition("VERIFIED")
            if rollback_after_verify:
                tx.transition("ROLLING_BACK")
                self._rollback_and_verify(tx, baseline)
                return self._unified(tx, out_extra)
            # 任务书03A §1：普通提交只提交原理图，PCB 同步是独立的显式请求
            # （toolkit.pcb_import_changes(ticket)），apply 内禁止隐式联动与终态直写。
            tx.transition("COMMITTED")
            tx.pcb = {"requested": False, "imported": False}
            tx.persist()
            return self._unified(tx, out_extra)

        # ---- 失败：ROLLING_BACK（禁止 PCB 导入）----
        tx.pcb = {"requested": False, "imported": False}
        tx.transition("ROLLING_BACK")
        self._rollback_and_verify(tx, baseline)
        return self._unified(tx, out_extra)

    # -- 事务内部件 ------------------------------------------------
    def _reset_tx_state(self) -> None:
        self.results = []
        self.created = {"components": [], "wires": [], "netLabels": [], "netFlags": []}
        self._modified_props = {}
        self._tx_set_props: dict[str, dict[str, Any]] = {}
        self._current_baseline = None

    def _identity(self) -> dict:
        tk = self.tk
        return {"projectId": getattr(tk, "project_id", "") or "",
                "schematicName": getattr(tk, "schematic_name", "") or "",
                "pageName": getattr(tk, "page_name", "") or "",
                "pageUuid": getattr(tk, "page_uuid", "") or "",
                "pcbUuid": getattr(tk, "pcb_uuid", "") or ""}

    def _safe_erc(self, stage: str, tx=None) -> dict:
        try:
            return parse_erc(self.tk.erc_check())
        except Exception as exc:  # noqa: BLE001
            parsed = parse_erc(None)
            parsed["note"] = f"{stage}: ERC 调用异常: {exc}"
            parsed["exception"] = str(exc)
            return parsed

    def _verify(self, operations, baseline, baseline_read, baseline_erc, tx,
                semantic_targets=None, identity=None) -> dict:
        out: dict[str, Any] = {"preflightPassed": True, "baselineErcState": baseline_erc.get("state")}
        try:
            self.tk.barriers()
            out["barriersPassed"] = True
        except Exception as exc:  # noqa: BLE001
            out["barriersPassed"] = False
            tx.add_error("barriers", exc)
        erc = self._safe_erc("verify_erc", tx)
        out["ercState"] = erc["state"]
        out["ercPassed"] = bool(erc["passed"])
        out["erc"] = {"gatePassed": erc.get("gatePassed"), "errorCount": erc.get("errorCount"),
                      "warningCount": erc.get("warningCount"), "errors": erc.get("errors"),
                      "warnings": erc.get("warnings"), "state": erc["state"], "note": erc.get("note")}
        # 新增错误 = 明细中不属于基线错误集合者（按类型+规则+位号签名）
        def sig(v):
            prims = tuple(sorted(str(p.get("designator") or p.get("name") or "") for p in (v.get("primitives") or []) if isinstance(p, dict)))
            return (v.get("type"), v.get("rule"), prims)
        base_sigs = [sig(v) for v in (baseline_erc.get("errors") or [])]
        new_errors = [v for v in (erc.get("errors") or []) if sig(v) not in base_sigs]
        out["erc"]["baselineErrorCount"] = baseline_erc.get("errorCount")
        out["erc"]["newErrorCount"] = len(new_errors)
        out["erc"]["newErrors"] = new_errors
        # 网表完整性
        try:
            after_read = self.tk.sch_read()
            nl = check_netlist(after_read)
        except Exception as exc:  # noqa: BLE001
            nl = {"passed": False, "reason": str(exc)}
            after_read = None
        out["netlistReadPassed"] = bool(nl["passed"])
        out["netlist"] = nl
        if after_read is not None and nl["passed"]:
            exp = check_expected_changes(operations, baseline_read, after_read)
            out["expectedChangesPassed"] = exp["passed"]
            out["expectedChanges"] = exp["details"]
        else:
            out["expectedChangesPassed"] = None
            out["expectedChanges"] = []
        # 语义验证（任务书04阶段A）：已请求目标时按判据判定，未请求为 None（不授修复通过）
        if semantic_targets:
            if after_read is not None and nl["passed"]:
                sem = verify_semantic_targets(semantic_targets, baseline_read, after_read, identity or self._identity())
            else:
                sem = {"requested": True, "verifierVersion": VERIFIER_VERSION, "passed": None, "targets": [],
                       "note": "网表回读不可用，语义验证无法进行"}
            out["semanticVerification"] = sem
            out["semanticRepairVerified"] = sem.get("passed")
        else:
            out["semanticVerification"] = {"requested": False, "passed": None, "targets": []}
            out["semanticRepairVerified"] = None
        semantic_gate = True if not semantic_targets else (out["semanticRepairVerified"] is True)
        out["passed"] = bool(out["barriersPassed"] and out["ercPassed"] and out["netlistReadPassed"]
                             and out["expectedChangesPassed"] is True
                             and len(new_errors) == 0 and semantic_gate)
        return out

    def _rollback_and_verify(self, tx, baseline) -> dict:
        rolled = self._rollback(baseline)
        tx.save_rollback({"attempted": True, "executed": True, "detail": rolled})
        verified, diff, consistent = False, {}, False
        after_baseline = None
        rb_errors = list(rolled.get("errors") or [])
        try:
            self.tk.barriers()
            after_read = self.tk.sch_read()
            after_baseline = normalize_baseline(after_read, self._identity())
            tx.save_after(after_baseline, suffix="rollback")
            diff = diff_baselines(baseline, after_baseline)
            consistent = bool(diff.get("consistent")) and not rb_errors and rolled.get("wiresRecreateFailed", 0) == 0
            verified = consistent
            tx.save_diff(diff)
        except Exception as exc:  # noqa: BLE001
            tx.add_error("rollback_verify", exc)
            diff = {"consistent": False, "differences": [{"kind": "rollback_read_failed", "error": str(exc)}], "identityChanges": []}
            tx.save_diff(diff)
        rb_view = {
            "attempted": True, "executed": True, "verified": verified,
            "consistent": consistent,
            "differences": diff.get("differences", []),
            "identityChanges": diff.get("identityChanges", []),
            "detail": rolled,
        }
        tx.save_rollback(rb_view)
        tx.rollback = rb_view
        # 回滚后 ERC 仅作记录（不参与一致性判定）
        erc_after = self._safe_erc("erc_after_rollback")
        tx.verification = {**tx.verification, "ercAfterRollback": {"state": erc_after.get("state"), "errorCount": erc_after.get("errorCount")}}
        tx.save_verification(tx.verification)
        if verified:
            tx.transition("ROLLED_BACK")
        else:
            tx.add_error("rollback_verify", "回滚后与基线不一致或关键恢复失败，进入 MANUAL_REVIEW")
            tx.transition("MANUAL_REVIEW")
        tx.persist()
        return rb_view

    def _unified(self, tx, out_extra: dict) -> dict:
        out: dict[str, Any] = dict(out_extra)
        out.update({
            "transactionId": tx.transaction_id,
            "status": tx.status,
            "execution": tx.execution or {"success": False, "appliedCount": 0},
            "verification": tx.verification,
            "pcb": tx.pcb,
            "rollback": tx.rollback,
            "manualReviewRequired": tx.manual_review_required,
            "errors": tx.errors,
            "transactionDir": str(tx.dir),
            "dryRun": False,
            "applied": (tx.execution or {}).get("appliedCount", 0),
            "results": [r.as_dict() for r in self.results],
        })
        # 兼容字段
        ver = tx.verification or {}
        out["erc"] = {"gatePassed": None, "totalCount": None, "byType": None,
                      "errorCount": None, "errors": [], "warnings": [], "state": "unavailable"}
        if "erc" in ver:
            out["erc"] = {"gatePassed": ver["erc"].get("gatePassed"), "totalCount": None,
                          "byType": None, "errorCount": ver["erc"].get("errorCount") or 0,
                          "errors": ver["erc"].get("errors") or [], "warnings": ver["erc"].get("warnings") or [],
                          "state": ver["erc"].get("state")}
        if tx.rollback:
            out["rolledBack"] = tx.rollback.get("detail") or tx.rollback
            out["created"] = {"components": [], "wires": [], "netLabels": [], "netFlags": []} if tx.status in ("ROLLED_BACK", "MANUAL_REVIEW") else self.created
        else:
            out["created"] = self.created
        if "ercAfterRollback" in (tx.verification or {}):
            out["ercAfterRollback"] = tx.verification["ercAfterRollback"]
        if tx.pcb.get("imported"):
            out["import"] = {"ok": True, "imported": True}
        tx.persist()
        return out

    def _netlist_view(self, read_data: dict) -> dict:
        try:
            rows = netlist_rows(read_data)
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}
        components: dict[str, list] = {}
        nets: dict[str, list] = {}
        for r in rows:
            components.setdefault(r.get("designator"), []).append({"pin": r.get("pinNumber"), "net": r.get("net") or None})
            if r.get("net"):
                nets.setdefault(r["net"], []).append(f"{r.get('designator')}.{r.get('pinNumber')}")
        return {"components": components, "nets": nets}

    def _capture_netlist(self) -> dict:
        try:
            return self._netlist_view(self.tk.sch_read())
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    # -- 预检 ------------------------------------------------------
    def _preflight(self, operations: list[dict], baseline: dict, *, rollback_after_verify: bool = False) -> dict:
        errors: list[str] = []
        existing = set((baseline.get("components") or {}).keys())
        planned: set[str] = set()
        for i, spec in enumerate(operations):
            where = f"第{i+1}条"
            if not isinstance(spec, dict):
                errors.append(f"{where}: 操作必须是对象")
                continue
            name = spec.get("op")
            if name not in self.OPS:
                errors.append(f"{where}: 不支持的操作 {name!r}")
                continue
            try:
                if name == "set_param":
                    des = spec.get("designator"); props = spec.get("properties")
                    if not isinstance(des, str) or not des:
                        errors.append(f"{where}: set_param 缺合法 designator")
                    elif des not in existing and des not in planned:
                        errors.append(f"{where}: set_param 器件 {des} 不存在（基线/同批计划内均无）")
                    if not isinstance(props, dict) or not props or not all(isinstance(k, str) and k for k in props):
                        errors.append(f"{where}: set_param properties 必须是非空对象")
                    elif rollback_after_verify and des in existing:
                        # 任务书04 A4 实测：真实 API 以 null 删除不存在属性会被拒，演示回滚不可逆 -> 预检拒绝
                        base_props = (((baseline.get("components") or {}).get(des) or {}).get("properties") or {})
                        absent = [k for k in props if k not in base_props]
                        if absent:
                            errors.append(f"{where}: 演示回滚模式禁止新增原本不存在的属性 {absent}（真实 API 无法删除，见 A4 实测）")
                    elif not all(isinstance(v, (str, int, float)) and str(v) != "" for v in props.values()):
                        errors.append(f"{where}: set_param properties 值必须是数值/非空字符串")
                elif name == "add_wire":
                    line = spec.get("line")
                    ok_pts = (isinstance(line, list) and len(line) >= 2 and all(
                        isinstance(p, (list, tuple)) and len(p) == 2 and all(isinstance(c, (int, float)) for c in p) for p in line))
                    if not ok_pts:
                        errors.append(f"{where}: add_wire line 必须是>=2个[x,y]数值点")
                    if not isinstance(spec.get("net", ""), str):
                        errors.append(f"{where}: add_wire net 必须是字符串")
                elif name == "add_net_label":
                    if not isinstance(spec.get("net"), str) or not spec.get("net"):
                        errors.append(f"{where}: add_net_label 缺 net")
                    if not all(isinstance(spec.get(k), (int, float)) for k in ("x", "y")):
                        errors.append(f"{where}: add_net_label x/y 必须是数值")
                elif name == "add_net_flag":
                    if not isinstance(spec.get("net"), str) or not spec.get("net"):
                        errors.append(f"{where}: add_net_flag 缺 net")
                    if not all(isinstance(spec.get(k), (int, float)) for k in ("x", "y")):
                        errors.append(f"{where}: add_net_flag x/y 必须是数值")
                    if spec.get("type", "Power") not in ("Power", "Ground", "AnalogGround", "ProtectGround"):
                        errors.append(f"{where}: add_net_flag type 非法")
                elif name in ("add_pullup", "add_decoupling"):
                    at = spec.get("at")
                    if not isinstance(at, str) or "." not in at:
                        errors.append(f"{where}: {name} at 必须是 位号.引脚 形式")
                    else:
                        try:
                            self.tk.resolve_pin_anchor(at)
                        except Exception as exc:  # noqa: BLE001
                            errors.append(f"{where}: {name} 锚点不可达: {exc}")
                    if name == "add_pullup" and not isinstance(spec.get("to"), str):
                        errors.append(f"{where}: add_pullup 缺目标网络 to")
                    des_new = spec.get("designator")
                    if des_new is not None:
                        if not isinstance(des_new, str) or not re.fullmatch(r"[A-Z]+\d+", des_new):
                            errors.append(f"{where}: 新位号 {des_new!r} 格式非法")
                        elif des_new in existing:
                            errors.append(f"{where}: 新位号 {des_new} 与基线已有器件冲突")
                        elif des_new in planned:
                            errors.append(f"{where}: 新位号 {des_new} 在同批重复")
                        else:
                            planned.add(des_new)
                    kw = spec.get("keyword", "0603WAF5101T5E" if name == "add_pullup" else "0603B104K500NT")
                    try:
                        found = self.tk.lib_search(kw)
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{where}: 库搜索失败: {exc}")
                        found = None
                    if found is not None and not found:
                        errors.append(f"{where}: 库中找不到器件 {kw}")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{where}: 预检异常: {exc}")
        return {"passed": not errors, "errors": errors}

    def _dry_run_plan(self, operations: list[dict], baseline: dict) -> list[dict]:
        planned = []
        for i, spec in enumerate(operations):
            item: dict[str, Any] = {"index": i, "op": spec.get("op"), "ok": True}
            try:
                if spec.get("op") == "set_param":
                    comp = (baseline.get("components") or {}).get(spec.get("designator"), {})
                    item["currentProperties"] = comp.get("properties")
                    item["newProperties"] = spec.get("properties")
                elif spec.get("op") in ("add_pullup", "add_decoupling"):
                    item["anchor"] = self.tk.resolve_pin_anchor(spec["at"])
            except Exception as exc:  # noqa: BLE001
                item["ok"] = False
                item["error"] = str(exc)
            planned.append(item)
        return planned

    # -- dry run ---------------------------------------------------
    def _dry_run(self, operations: list[dict], snapshot: Snapshot) -> dict:
        """只做前置解析：确认器件存在、引脚取得到坐标、库搜得到料。"""
        planned = []
        for i, spec in enumerate(operations):
            name = spec["op"]
            item: dict[str, Any] = {"index": i, "op": name, "ok": True}
            try:
                if name == "set_param":
                    comp = self.tk._find_component(spec["designator"])
                    item["target"] = comp.get("designator")
                    item["currentValue"] = comp.get("value")
                    item["newProperties"] = spec.get("properties", {})
                elif name in ("add_wire", "add_net_label", "add_net_flag"):
                    item["args"] = {k: v for k, v in spec.items() if k != "op"}
                elif name in ("add_pullup", "add_decoupling"):
                    anchor = self.tk.resolve_pin_anchor(spec["at"])
                    item["anchor"] = anchor
                    found = self.tk.lib_search(spec.get("keyword", "0603WAF5101T5E"))
                    item["library"] = found[0] if found else None
                    if not found:
                        raise PatchError(f"库中找不到器件: {spec.get('keyword')}")
            except Exception as exc:  # noqa: BLE001
                item["ok"] = False
                item["error"] = str(exc)
            planned.append(item)
        return {"dryRun": True, "planned": planned, "snapshotTaken": True}

    # -- 回滚 ------------------------------------------------------
    def _rollback(self, baseline: dict) -> dict:
        """按所有权回滚并收集恢复失败（全部权不扩大：外部图元不动）。

        所有权规则：只删本次事务记录创建的图元 ID，加上「与新建导线几何重合的
        合并替代导线」（编辑器合并同网导线时会换 ID）。与两者无关的新增图元
        （例如事务期间外部新增器件）保留，事后差异比较会如实报告。
        """
        rolled = {"netLabels": 0, "netFlags": 0, "wires": 0, "components": 0,
                  "propsRestored": 0, "propsRestoreFailed": 0, "wiresRecreated": 0,
                  "wiresRecreateFailed": 0, "errors": []}
        base_b = baseline or {}
        try:
            snap_now = self.tk.sch_snapshot()
        except Exception as exc:  # noqa: BLE001
            rolled["errors"].append(f"回滚前快照失败: {exc}")
            return rolled
        base_wire_ids = {w.get("primitiveId") for w in base_b.get("wires") or []}
        base_wire_geoms = {self._geom_key(w.get("line")) for w in base_b.get("wires") or []}
        created_wire_geoms = set()
        for w in snap_now.get("wires") or []:
            if w.get("id") in self.created.get("wires", []):
                created_wire_geoms.add(self._geom_key(w.get("line")))
        # --- 0) 还原被改参数（先核实当前值仍属本事务；外部再改过则保留外部值并报冲突）---
        current_props: dict[str, dict] = {}
        try:
            cur_read = self.tk.sch_read()
            for c in cur_read.get("components") or []:
                current_props[c.get("designator")] = c.get("otherProperty") or {}
        except Exception as exc:  # noqa: BLE001
            rolled["errors"].append(f"属性归属核实失败（无法回读）: {exc}")
        for des, slots in list(self._modified_props.items()):
            if not slots:
                continue
            restore = {}
            conflict = False
            for k, (present, orig) in slots.items():
                expected_set = (self._tx_set_props.get(des) or {}).get(k)
                current_val = current_props.get(des, {}).get(k)
                if expected_set is not None and current_props and str(current_val) != str(expected_set):
                    conflict = True
                    rolled["errors"].append(
                        f"属性归属冲突 {des}.{k}: 本事务写入值={expected_set!r} 当前值={current_val!r}（疑似外部修改，保留外部值不覆盖）")
                    continue
                restore[k] = orig if present else None
            if conflict:
                rolled["propsRestoreFailed"] += 1
                continue
            if not restore:
                continue
            try:
                self.tk.sch_update_component(des, restore)
                rolled["propsRestored"] += 1
            except Exception as exc:  # noqa: BLE001
                rolled["propsRestoreFailed"] += 1
                rolled["errors"].append(f"属性恢复失败 {des}: {exc}")
        # --- 1) 只删本次创建的器件 ---
        present_comp = {c["id"]: c for c in snap_now.get("components") or []}
        cand_comps = [pid for pid in self.created.get("components", []) if pid in present_comp]
        if cand_comps:
            try:
                self.tk.sch_remove(component_ids=cand_comps, with_wires=False)
                rolled["components"] = len(cand_comps)
            except Exception as exc:  # noqa: BLE001
                rolled["errors"].append(f"删除新建器件失败: {exc}")
        # --- 2) 标签/符号：只删本次创建 ---
        present_attrs = {a["id"] for a in snap_now.get("attributes") or []}
        cand_labels = [pid for pid in self.created.get("netLabels", []) if pid in present_attrs]
        if cand_labels:
            try:
                self.tk.sch_remove(net_label_ids=cand_labels)
                rolled["netLabels"] = len(cand_labels)
            except Exception as exc:  # noqa: BLE001
                rolled["errors"].append(f"删除新建标签失败: {exc}")
        present_flags = {f["id"] for f in snap_now.get("netFlags") or []}
        cand_flags = [pid for pid in self.created.get("netFlags", []) if pid in present_flags]
        if cand_flags:
            try:
                self.tk.sch_remove(net_flag_ids=cand_flags)
                rolled["netFlags"] = len(cand_flags)
            except Exception as exc:  # noqa: BLE001
                rolled["errors"].append(f"删除新建符号失败: {exc}")
        # --- 3) 导线：本次创建的 + 合并替代的（几何与新建重合且非基线 ID）---
        cand_wires = []
        for w in snap_now.get("wires") or []:
            wid = w.get("id")
            if wid in self.created.get("wires", []):
                cand_wires.append(wid)
            elif wid not in base_wire_ids and self._geom_key(w.get("line")) in created_wire_geoms:
                cand_wires.append(wid)
        if cand_wires:
            try:
                self.tk.sch_remove(wire_ids=cand_wires)
                rolled["wires"] = len(cand_wires)
            except Exception as exc:  # noqa: BLE001
                rolled["errors"].append(f"删除新建导线失败: {exc}")
        # --- 4) 重建消失的基线导线（按几何判缺失，不看 ID）---
        try:
            after = self.tk.sch_snapshot()
            present_geoms = {self._geom_key(w.get("line")) for w in after.get("wires") or []}
            for w in base_b.get("wires") or []:
                key = self._geom_key(w.get("line"))
                if key in present_geoms:
                    continue
                line = w.get("line") or []
                if not line:
                    continue
                pts = [list(line[0])]
                for (x1, y1), (x2, y2) in zip(line, line[1:]):
                    if x1 != x2 and y1 != y2:
                        pts.append([x2, y1])
                    if [x2, y2] != pts[-1]:
                        pts.append([x2, y2])
                try:
                    self.tk.sch_add_wire(pts, w.get("net") or "")
                    rolled["wiresRecreated"] += 1
                    present_geoms.add(key)
                except Exception as exc:  # noqa: BLE001
                    rolled["wiresRecreateFailed"] += 1
                    rolled["errors"].append(f"导线重建失败 net={w.get('net')}: {exc}")
        except Exception as exc:  # noqa: BLE001
            rolled["errors"].append(f"导线重建阶段失败: {exc}")
        self.created = {"components": [], "wires": [], "netLabels": [], "netFlags": []}
        self._modified_props = {}
        return rolled

    @staticmethod
    def _geom_key(line) -> tuple:
        if not line:
            return ()
        if isinstance(line[0], (list, tuple)):
            return tuple(tuple(p) for p in line)
        flat = list(line)
        return tuple((flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2))

    # -- 单条操作 --------------------------------------------------
    def _op_set_param(self, spec: dict) -> dict:
        des = spec["designator"]
        # 原值以事务基线为准（首次写入前原值；同属性多次修改保留最初值）
        base_props = (((self._current_baseline or {}).get("components") or {}).get(des) or {}).get("properties") or {}
        slot = self._modified_props.setdefault(des, {})
        for k in (spec.get("properties") or {}):
            if k not in slot:
                if k in base_props:
                    slot[k] = (True, base_props[k])
                else:
                    slot[k] = (False, None)
        self._tx_set_props.setdefault(des, {}).update(spec.get("properties") or {})
        res = self.tk.sch_update_component(des, spec["properties"])
        return {"designator": des, "before": res.get("before"), "after": res.get("after")}

    def _op_add_wire(self, spec: dict) -> dict:
        res = self.tk.sch_add_wire(spec["line"], spec.get("net", ""))
        self.created["wires"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": res.get("net")}

    def _op_add_net_label(self, spec: dict) -> dict:
        res = self.tk.sch_add_net_label(spec["net"], spec["x"], spec["y"],
                                        spec.get("rotation", 0))
        self.created["netLabels"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": spec["net"]}

    def _op_add_net_flag(self, spec: dict) -> dict:
        res = self.tk.sch_add_net_flag(spec["net"], spec["x"], spec["y"],
                                       spec.get("type", "Power"), spec.get("rotation", 0))
        self.created["netFlags"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": spec["net"], "type": spec.get("type")}

    #: 放置中心的估算半间距（mil），仅用于粗定位；电气连线一律使用器件返回的实际引脚坐标
    #: （真实实验实测：电阻符号半间距 20mil、电容符号 15mil，按 20 估算会连空电容近端）。
    PIN_HALF_SPAN = 20
    #: 引线外延长度（mil）
    STUB = 40

    def _place_two_pin_part(self, keyword: str, designator: str | None,
                            value: str, near_xy: tuple[float, float],
                            axis: str, direction: int,
                            properties_key: str = "Value") -> tuple[dict, dict, dict]:
        """放置一个两脚器件，让它的**近端引脚精确落在 `near_xy` 上**。

        这是补丁几何正确性的核心：`sch_add_component` 的 x/y 是器件**锚点（中心）**，
        不是引脚连接点。若直接把中心放在引线末端，引脚会偏出半个身位，电气上根本不通。

        Args:
            axis: 'x' 或 'y'，器件长轴朝向。
            direction: +1/-1，远端引脚相对近端的方向。

        Returns:
            (器件结果, 近端引脚, 远端引脚)
        """
        span = self.PIN_HALF_SPAN
        near_x, near_y = near_xy
        if axis == "x":
            cx = near_x + span * direction
            cy = near_y
            rotation = 0
        else:
            cx = near_x
            cy = near_y + span * direction
            rotation = 90

        part = self.tk.sch_add_component(
            keyword=keyword, x=cx, y=cy, designator=designator,
            properties={properties_key: value},
        )
        self.created["components"].append(part["primitiveId"])

        pins = part.get("pins") or []
        if len(pins) < 2:
            raise PatchError(f"器件 {keyword} 只返回 {len(pins)} 个引脚，无法确定连接点")

        # 近端 = 离 near_xy 最近的那个引脚；远端 = 另一个
        def dist(p: dict) -> float:
            return (p["x"] - near_x) ** 2 + (p["y"] - near_y) ** 2

        ordered = sorted(pins, key=dist)
        near_pin, far_pin = ordered[0], ordered[1]
        return part, near_pin, far_pin

    def _two_pin_chain(self, spec: dict, *, default_keyword: str, default_value: str,
                       to_net: str, flag_type: str, part_label: str) -> dict:
        """两脚器件链：先放器件，再用其**实际引脚坐标**连两端引线（不假设半间距）。

        历史教训（真实实验 B）：电阻符号半间距 20mil、电容符号 15mil，旧实现按 20mil
        估算 stubEnd 会让电容近端差 5mil 连不上。新流程：估算中心放置 -> 从返回的
        pins 里按距锚点远近定近/远端 -> 引线端点一律使用实际引脚坐标。
        """
        at = spec["at"]
        keyword = spec.get("keyword", default_keyword)
        value = spec.get("value", default_value)
        designator = spec.get("designator")
        anchor = self.tk.resolve_pin_anchor(at)
        if anchor.get("x") is None:
            raise PatchError(f"引脚 {at} 取不到几何坐标，无法外延引线")
        side = (anchor.get("side") or "left").lower()
        axis = "y" if side in ("top", "bottom") else "x"
        direction = {"left": -1, "right": 1, "bottom": -1, "top": 1}.get(side, -1)
        # 估算 stubEnd 仅用于决定器件中心粗位置，电气连接不依赖该估算值
        sx = anchor["x"] + (direction * self.STUB if axis == "x" else 0)
        sy = anchor["y"] + (direction * self.STUB if axis == "y" else 0)
        part, near_pin, far_pin = self._place_two_pin_part(
            keyword, designator, value, (sx, sy), axis, direction)
        nx, ny = near_pin["x"], near_pin["y"]
        fx0, fy0 = far_pin["x"], far_pin["y"]
        wire1 = self.tk.sch_add_wire([[anchor["x"], anchor["y"]], [nx, ny]], anchor.get("net") or "")
        self.created["wires"].append(wire1["primitiveId"])
        fx = fx0 + (direction * self.STUB if axis == "x" else 0)
        fy = fy0 + (direction * self.STUB if axis == "y" else 0)
        wire2 = self.tk.sch_add_wire([[fx0, fy0], [fx, fy]], to_net)
        self.created["wires"].append(wire2["primitiveId"])
        flag_rot = {"right": 0, "left": 180, "top": 90, "bottom": 270}.get(side, 0)
        flag = self.tk.sch_add_net_flag(to_net, fx, fy, flag_type, flag_rot)
        self.created["netFlags"].append(flag["primitiveId"])
        return {
            "at": at, "anchor": {"x": anchor["x"], "y": anchor["y"], "side": side, "net": anchor.get("net")},
            "stubEnd": [nx, ny],
            part_label: {
                "primitiveId": part["primitiveId"], "designator": part.get("designator"), "value": value,
                "nearPin": {"number": near_pin["pinNumber"], "x": nx, "y": ny},
                "farPin": {"number": far_pin["pinNumber"], "x": fx0, "y": fy0},
            },
            "farEnd": [fx, fy],
            "wires": [wire1["primitiveId"], wire2["primitiveId"]],
            "netFlag": {"net": to_net, "x": fx, "y": fy, "primitiveId": flag["primitiveId"]},
        }

    def _op_add_pullup(self, spec: dict) -> dict:
        """复合操作：锚点引线 -> 上拉电阻 -> 远端引线 -> 电源符号（实际引脚坐标）。"""
        # 任务书 06 实测修正：旧实现把默认料号写死成 5.1k 的 0603WAF5101T5E，
        # 即使调用方要 4.7k 也照样放 5.1k 件、只把 Value 写成 4.7k ——
        # 语义验证器按「实际型号/描述与 Value 冲突」判失败（这是对的），
        # 但根因是选料没跟随请求值。这里按请求阻值选对应料号，
        # 选不到就明确报错，绝不「贴错标签」。
        spec = dict(spec)
        if not spec.get("keyword"):
            keyword = self._resistor_keyword_for(spec.get("value"))
            if keyword is None:
                raise PatchError(
                    f"找不到与阻值 {spec.get('value')!r} 匹配的电阻料号；"
                    f"请显式传 keyword，禁止用其它阻值料号冒充")
            spec["keyword"] = keyword
        return self._two_pin_chain(spec, default_keyword="0603WAF5101T5E", default_value="5.1k",
                                   to_net=spec["to"], flag_type="Power", part_label="resistor")

    #: 项目内已实测过的电阻料号（阻值 -> 0603WAF 系列料号）
    RESISTOR_KEYWORDS = {
        100.0: "0603WAF1000T5E", 1000.0: "0603WAF1001T5E",
        2000.0: "0603WAF2001T5E", 2200.0: "0603WAF2200T5E",
        4700.0: "0603WAF4701T5E", 5100.0: "0603WAF5101T5E",
        10000.0: "0603WAF1002T5E", 100000.0: "0603WAF1003T5E",
        220000.0: "0603WAF2203T5E",
    }

    def _resistor_keyword_for(self, value) -> str | None:
        """按阻值挑料号；无法解析或未收录则返回 None（由调用方决定报错）。"""
        try:
            from .semantic_verification import parse_resistance_ohms
            ohms = parse_resistance_ohms(value)
        except Exception:  # noqa: BLE001
            ohms = None
        if ohms is None:
            return None
        for k, kw in self.RESISTOR_KEYWORDS.items():
            if abs(k - ohms) <= max(1e-9, ohms * 1e-6):
                return kw
        return None

    def _op_add_decoupling(self, spec: dict) -> dict:
        """复合操作：锚点引线 -> 去耦电容 -> 远端引线 -> 地符号（实际引脚坐标）。"""
        return self._two_pin_chain(spec, default_keyword="0603B104K500NT", default_value="100nF",
                                   to_net=spec.get("to", "GND"), flag_type="Ground", part_label="capacitor")
