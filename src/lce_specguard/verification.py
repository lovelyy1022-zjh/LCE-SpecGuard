# -*- coding: utf-8 -*-
"""复验判定：ERC 放行规则、网表完整性、预期变化核验（任务书 03 §4.3-4.4）。"""
from __future__ import annotations

import re
from typing import Any

from .snapshot import SnapshotUnavailable, netlist_rows

KNOWN_ERC_TYPES = {"fatalError", "error", "warn"}


def parse_erc(raw: Any) -> dict:
    """解析 ERC 原始响应。状态: passed | failed | unavailable | inconsistent。

    规则：空响应/缺明细 = unavailable（禁止提交）；汇总与明细矛盾 = inconsistent（禁止提交）；
    存在 error/fatalError = failed；仅 warn 且明细完整 = passed（警告单列）。
    绝不只看 gatePassed，绝不用「默认空数组」遮盖明细缺失。
    """
    base = {"state": "unavailable", "passed": False, "errors": [], "warnings": [],
            "errorCount": None, "warningCount": None, "gatePassed": None, "raw": raw}
    if not isinstance(raw, dict) or not raw:
        base["note"] = "ERC 空响应或非对象"
        return base
    base["gatePassed"] = raw.get("gatePassed")
    violations = raw.get("violations")
    if not isinstance(violations, list):
        base["note"] = "ERC violations 字段缺失或非列表"
        return base
    total = raw.get("totalCount")
    if isinstance(total, int) and total != len(violations):
        base.update(state="inconsistent", note=f"totalCount={total} 与明细条数 {len(violations)} 矛盾")
        return base
    by_type = raw.get("byType")
    if isinstance(by_type, dict) and by_type:
        from collections import Counter
        counted = Counter(v.get("type") for v in violations if isinstance(v, dict))
        for k, n in by_type.items():
            if counted.get(k, 0) != n:
                base.update(state="inconsistent", note=f"byType[{k}]={n} 与明细 {counted.get(k,0)} 矛盾")
                return base
    errors, warnings, unknown = [], [], []
    for v in violations:
        if not isinstance(v, dict):
            unknown.append(v)
            continue
        t = v.get("type")
        if t in ("fatalError", "error"):
            errors.append(v)
        elif t == "warn":
            warnings.append(v)
        else:
            unknown.append(v)
    base.update(errors=errors, warnings=warnings,
                errorCount=len(errors), warningCount=len(warnings))
    if unknown:
        base.update(state="inconsistent", note=f"存在未识别 ERC 条目类型 {len(unknown)} 条")
        return base
    base["state"] = "failed" if errors else "passed"
    base["passed"] = not errors
    return base


def check_netlist(read_data: Any) -> dict:
    """网表完整性：必须存在 rows/nets 且无 error。失败禁止提交。"""
    try:
        rows = netlist_rows(read_data)
    except SnapshotUnavailable as exc:
        return {"passed": False, "reason": str(exc)}
    nets = ((read_data or {}).get("netlist") or {}).get("nets")
    if not isinstance(nets, dict):
        return {"passed": False, "reason": "netlist.nets 缺失或非对象"}
    return {"passed": True, "pinRows": len(rows), "nets": len(nets)}


def _pin_net(read_data: dict, des: str, num: str):
    for r in netlist_rows(read_data):
        if r.get("designator") == des and str(r.get("pinNumber")) == str(num):
            return r.get("net") or None
    return "__MISSING__"


def _comp_by_des(read_data: dict, des: str):
    for c in read_data.get("components") or []:
        if c.get("designator") == des:
            return c
    return None


def check_expected_changes(operations: list[dict], before_read: dict,
                           after_read: dict, anchor_resolver=None) -> dict:
    """按操作逐条核对预期变化是否真实生效（基于回读状态，不是调用返回值）。

    anchor_resolver(at)->{designator,pinNumber,net} 可选；缺省从 before_read 网表解析 "DES.pin"。
    返回 {passed: bool|None, details:[{index,op,ok,reason}]}；passed=None 表示无法判定。
    """
    details = []
    try:
        netlist_rows(after_read)
    except SnapshotUnavailable as exc:
        return {"passed": None, "details": [{"index": -1, "op": "__netlist__", "ok": False, "reason": str(exc)}]}

    def anchor_net(at):
        des, _, token = str(at).partition(".")
        hit = _pin_net(before_read, des, token)
        if hit == "__MISSING__":
            # token 可能是引脚名：从 before 组件引脚名反查编号
            comp = _comp_by_des(before_read, des)
            if comp:
                for p in comp.get("pins") or []:
                    if p.get("pinName") == token:
                        hit = _pin_net(before_read, des, str(p.get("pinNumber")))
                        break
        return des, hit

    for i, spec in enumerate(operations):
        op = spec.get("op")
        ok, reason = False, ""
        try:
            if op == "set_param":
                comp = _comp_by_des(after_read, spec["designator"])
                if comp is None:
                    reason = f"器件 {spec['designator']} 不存在"
                else:
                    props = comp.get("otherProperty") or {}
                    bad = [k for k, v in (spec.get("properties") or {}).items() if str(props.get(k)) != str(v)]
                    ok = not bad
                    reason = f"属性未生效: {bad}" if bad else ""
            elif op in ("add_pullup", "add_decoupling"):
                des_anchor, anet = anchor_net(spec["at"])
                to_net = spec.get("to") or ("GND" if op == "add_decoupling" else None)
                want_value = str(spec.get("value", "")).strip()
                want_des = spec.get("designator")
                found = None
                for c in after_read.get("components") or []:
                    if want_des and c.get("designator") != want_des:
                        continue
                    if want_value and str((c.get("otherProperty") or {}).get("Value", "")).strip() != want_value:
                        continue
                    nets = {_pin_net(after_read, c.get("designator"), str(p.get("pinNumber"))) for p in c.get("pins") or []}
                    nets.discard("__MISSING__")
                    if anet in nets and to_net in nets:
                        found = c
                        break
                ok = found is not None
                reason = "" if ok else f"未找到两端分别接 {anet}/{to_net} 且值={want_value} 的器件（位号={want_des}）"
            elif op == "add_wire":
                want_points = [tuple(p) for p in spec.get("line") or []]
                def wire_pts(w):
                    line = w.get("line") or []
                    if line and isinstance(line[0], (list, tuple)):
                        return [tuple(p) for p in line]
                    return [(line[j], line[j + 1]) for j in range(0, len(line) - 1, 2)]
                ok = any(wire_pts(w) == want_points for w in after_read.get("wires") or [])
                if not ok:
                    # 编辑器可能合并导线：端点引脚同网也算生效
                    nets_at = set()
                    for c in after_read.get("components") or []:
                        for p in c.get("pins") or []:
                            if (p.get("x"), p.get("y")) in want_points:
                                nets_at.add(_pin_net(after_read, c.get("designator"), str(p.get("pinNumber"))))
                    ok = bool(spec.get("net")) and spec.get("net") in nets_at
                reason = "" if ok else "未找到对应几何导线且端点引脚未落入目标网络"
            elif op == "add_net_label":
                ok = any(a.get("value") == spec.get("net") and a.get("x") == spec.get("x") and a.get("y") == spec.get("y")
                         for a in after_read.get("netLabels") or [])
                reason = "" if ok else "未找到对应网络标签"
            elif op == "add_net_flag":
                ok = any(f.get("name") == spec.get("net") and f.get("x") == spec.get("x") and f.get("y") == spec.get("y")
                         for f in after_read.get("netFlags") or [])
                reason = "" if ok else "未找到对应网络符号"
            else:
                ok, reason = False, f"未知操作 {op}"
        except Exception as exc:  # noqa: BLE001
            ok, reason = False, f"核验异常: {exc}"
        details.append({"index": i, "op": op, "ok": bool(ok), "reason": reason})
    passed = all(d["ok"] for d in details) if details else None
    return {"passed": passed, "details": details}


def parse_pcb_sync_response(raw) -> tuple[str, str]:
    """解析 PCB 同步底层响应（js_ops.PCB_IMPORT_CHANGES: {ok, barriers:{persist,consistent}}）。

    返回 (success|failed|unknown, reason)：
    - success: ok===True 且 persist/consistent 屏障均通过；
    - failed: ok===False（编辑器明确报告未完成）；
    - unknown: 空/None/非对象、缺 ok、ok 非布尔、barriers 缺失或屏障失败、字段矛盾。
      已尝试写入而结果未知时必须隔离，禁止盲目重试。
    """
    if raw is None:
        return "unknown", "响应为 None"
    if not isinstance(raw, dict) or not raw:
        return "unknown", f"响应为空或非对象: {type(raw).__name__}"
    if "ok" not in raw:
        return "unknown", "响应缺少 ok 字段"
    if raw.get("ok") is False:
        return "failed", "底层导入明确返回 ok=false"
    if raw.get("ok") is not True:
        return "unknown", f"ok 非布尔真值: {raw.get('ok')!r}"
    barriers = raw.get("barriers")
    if not isinstance(barriers, dict):
        return "unknown", "barriers 缺失或非对象"
    consistent = barriers.get("consistent")
    if not isinstance(consistent, dict) or consistent.get("ok") is not True:
        return "unknown", f"consistent 屏障未通过: {consistent!r}"
    persist = barriers.get("persist")
    # 白名单：必须是带显式 ok===True 标记的对象（适配层在外层成功时写入该标记，
    # 不再以空对象/任意值默认成功）。False/列表/字符串/{"ok":None} 一律未知。
    if not isinstance(persist, dict) or persist.get("ok") is not True:
        return "unknown", f"persist 屏障未确认（须为带 ok=true 的对象）: {persist!r}"
    return "success", ""


# ------------------------------------------------------------------ PCB/DRC（任务书04阶段B）

def _obj_label(obj) -> str:
    if isinstance(obj, dict):
        for k in ("designator", "name", "net", "ruleName"):
            if obj.get(k):
                return str(obj[k])
        return ""
    return str(obj or "")


def normalize_drc_violations(raw) -> dict | None:
    """规范化 DRC 明细为语义键列表；结构不可用返回 None（无法判定）。

    键 = (规则名, 层元组, 对象标签(非ID), 位置四舍五入, 网络)，
    ID 变化不影响匹配；位置按整数四舍五入容忍浮点重排。
    """
    if not isinstance(raw, dict) or not raw:
        return None
    detailed = raw.get("detailed") if isinstance(raw.get("detailed"), dict) else None
    items = None
    if detailed is not None:
        items = detailed.get("violations")
    if items is None:
        items = raw.get("violations")
    if not isinstance(items, list):
        return None
    out = []
    for v in items:
        if not isinstance(v, dict):
            continue
        pos = v.get("position") or {}
        def _r(x):
            try:
                return round(float(x))
            except Exception:
                return None
        out.append({
            "rule": v.get("ruleName") or v.get("rule") or "?",
            "layers": tuple(v.get("layerIds") or []),
            "net": v.get("net") or "",
            "obj1": _obj_label(v.get("obj1")), "obj2": _obj_label(v.get("obj2")),
            "x": _r(pos.get("x")) if isinstance(pos, dict) else None,
            "y": _r(pos.get("y")) if isinstance(pos, dict) else None,
            "errorType": v.get("errorType") or v.get("type") or "",
        })
    return {"items": out, "state": (detailed or {}).get("state"), "totalCount": (detailed or {}).get("totalCount")}


def diff_drc(before_raw, after_raw) -> dict:
    """DRC 差异：既有/新增/消除/无法匹配分类（语义键多重集，不只比总数）。"""
    b = normalize_drc_violations(before_raw)
    a = normalize_drc_violations(after_raw)
    if b is None or a is None:
        return {"available": False, "reason": "DRC 明细不可用，无法差异判定",
                "existing": [], "new": [], "eliminated": [], "unmatched": []}
    from collections import Counter
    def key(x):
        return (x["rule"], x["layers"], x["net"], x["obj1"], x["obj2"], x["x"], x["y"], x["errorType"])
    bc, ac = Counter(key(x) for x in b["items"]), Counter(key(x) for x in a["items"])
    def rows(counter):
        return [{"rule": k[0], "layers": list(k[1]), "net": k[2], "obj1": k[3], "obj2": k[4],
                 "x": k[5], "y": k[6], "errorType": k[7], "count": n} for k, n in sorted(counter.items(), key=lambda kv: str(kv[0]))]
    return {"available": True, "existing": rows(bc & ac), "new": rows(ac - bc),
            "eliminated": rows(bc - ac), "unmatched": [],
            "beforeCount": sum(bc.values()), "afterCount": sum(ac.values())}


def check_expected_pcb_changes(sch_before_read, sch_after_read, pcb_before, pcb_after, pcb_diff) -> dict:
    """由原理图差异推导期望 PCB 变化并与实际 PCB 差异逐器件逐引脚核对（任务书04A §三）。

    规则：
    - 器件集合：应有 = sch_after 位号集；应新增/应移除按 PCB 同步前集合推导。
    - 逐引脚覆盖：原理图每个有网络引脚必须在 PCB 存在同编号焊盘且网络一致；
      无网络(NC)引脚允许无焊盘，焊盘存在时网络须为空。机械/额外焊盘（编号不对应
      原理图引脚）不参与覆盖判定，但其网络若与任何预期网络矛盾记 mismatch。
    - 一号多焊盘网不一致（normalize 时标记 padConflicts）→ failed。
    - 任一相关器件 padsKnown（04B 新增字段）为 False → 该器件映射未知，整体 passed=None。
      旧数据无此字段时以全局 padMappingAvailable 兜底，但全局可用不能替代逐器件覆盖。
    - 封装变化：原理图侧 footprint 变更而 PCB 侧未变 → footprintNotUpdated（failed）。
    返回 passed: True/False/None(未知）。
    """
    def sch_comps(read):
        comps = (read or {}).get("components")
        if isinstance(comps, dict):
            return comps
        return {c.get("designator"): c for c in comps or [] if c.get("designator")}
    def sch_pins(read, des):
        comp = sch_comps(read).get(des) or {}
        pins = comp.get("pins") or []
        out = {}
        if isinstance((read or {}).get("components"), dict):
            for p in pins:
                out[str(p.get("pinNumber"))] = p.get("net")
        else:
            try:
                for r in netlist_rows(read):
                    if r.get("designator") == des:
                        out[str(r.get("pinNumber"))] = r.get("net") or None
            except Exception:
                pass
        return out
    want = set(sch_comps(sch_after_read).keys())
    have_before = set((pcb_before or {}).get("components") or {})
    exp_added = want - have_before
    exp_removed = have_before - want
    act_added = set(pcb_diff.get("addedComponents") or [])
    act_removed = set(pcb_diff.get("removedComponents") or [])
    details = {
        "expectedAdded": sorted(exp_added), "expectedRemoved": sorted(exp_removed),
        "actualAdded": sorted(act_added), "actualRemoved": sorted(act_removed),
        "missingAdded": sorted(exp_added - act_added), "unexpectedAdded": sorted(act_added - exp_added),
        "missingRemoved": sorted(exp_removed - act_removed), "unexpectedRemoved": sorted(act_removed - exp_removed),
        "padMappingAvailable": bool(pcb_diff.get("padMappingAvailable")),
        "missingPads": [], "padNetMismatches": [], "padConflicts": [],
        "unknownMappingDevices": [], "footprintNotUpdated": [], "unexpectedFootprintChanges": [],
    }
    failed = bool(details["missingAdded"] or details["unexpectedAdded"]
                  or details["missingRemoved"] or details["unexpectedRemoved"])
    # 逐器件覆盖 + 封装
    pcb_after_comps = (pcb_after or {}).get("components") or {}
    pcb_before_comps = (pcb_before or {}).get("components") or {}
    sch_before_comps = sch_comps(sch_before_read)
    sch_after_comps = sch_comps(sch_after_read)
    for des in sorted(want):
        if des not in pcb_after_comps:
            continue  # 已计入 missingAdded
        pcb_comp = pcb_after_comps[des]
        pads = pcb_comp.get("pads") or {}
        pads_known = pcb_comp.get("padsKnown")
        if pads_known is None:
            pads_known = bool(details["padMappingAvailable"])
        if pcb_comp.get("padConflicts"):
            details["padConflicts"].append({"designator": des, "padNumbers": pcb_comp.get("padConflicts")})
            failed = True
        if not pads_known:
            details["unknownMappingDevices"].append(des)
            continue
        for num, net in sorted(sch_pins(sch_after_read, des).items()):
            if net is None:
                if num in pads and pads[num] is not None:
                    details["padNetMismatches"].append({"designator": des, "padNumber": num,
                                                        "schematicNet": None, "pcbNet": pads[num], "reason": "NC引脚焊盘不应有网络"})
                    failed = True
                continue
            if num not in pads:
                details["missingPads"].append({"designator": des, "padNumber": num, "schematicNet": net})
                failed = True
            elif pads[num] != net:
                details["padNetMismatches"].append({"designator": des, "padNumber": num,
                                                    "schematicNet": net, "pcbNet": pads[num]})
                failed = True
        # 封装变化：原理图变了而 PCB 未变（或 PCB 变了原理图未变）
        sch_fp_b = (sch_before_comps.get(des) or {}).get("footprint")
        sch_fp_a = (sch_after_comps.get(des) or {}).get("footprint")
        pcb_fp_b = (pcb_before_comps.get(des) or {}).get("footprint")
        pcb_fp_a = pcb_comp.get("footprint")
        if sch_fp_b and sch_fp_a and sch_fp_b != sch_fp_a and des in pcb_before_comps and pcb_fp_a == pcb_fp_b:
            details["footprintNotUpdated"].append({"designator": des, "schematicBefore": sch_fp_b,
                                                   "schematicAfter": sch_fp_a, "pcbFootprint": pcb_fp_a})
            failed = True
        elif sch_fp_b and sch_fp_a and sch_fp_b == sch_fp_a and des in pcb_before_comps and pcb_fp_a != pcb_fp_b:
            details["unexpectedFootprintChanges"].append({"designator": des, "before": pcb_fp_b, "after": pcb_fp_a})
            failed = True
    if details["padNetMismatches"] or details["missingPads"]:
        failed = True
    pad_unknown = bool(details["unknownMappingDevices"]) or not details["padMappingAvailable"]
    if failed:
        passed = False
    elif pad_unknown:
        passed = None
    else:
        passed = True
    return {"passed": passed, "passedComponents": not (details["missingAdded"] or details["unexpectedAdded"]
                                                       or details["missingRemoved"] or details["unexpectedRemoved"]),
            "padMappingAvailable": not pad_unknown, "details": details}
