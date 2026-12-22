# -*- coding: utf-8 -*-
"""09 中文报告与同源 JSON（任务书 09 §3.C）。

一份报告必须让用户沿着**每一项结论**找到：原始引脚 → 规格 → 模型回答 → 复核经过 →
预检结果。因此报告不是把 review.json 美化一遍，而是把六条通道并列渲染：

    1. 结论           最终 confirmed / pending / rejected
    2. 原始依据       本网成员、电容路径、电阻、供电域（模型当时收到的卡片）
    3. 查证过程       规格查询逐次调用（命中/未命中/冲突/原件缺失/被篡改）
    4. 首答与复答差异  首答 → 触发原因 → 取证件与返回 → 复答 → 分歧
    5. 预检情况       只读预检通过/拒绝/未请求，并明确「未执行写入」
    6. 下一步         用户可执行的核查建议

中文 Markdown 与 JSON 全部从 :func:`build_report` 同一结构渲染，不各写一遍。

刻意写清的几件事
    - 所有操作都标注**是否执行**：09 全程只读，``executed`` 恒为 false；
    - 旧事务回放来自 07，**不是**本轮修复，报告里单独标 ``origin="07"``；
    - 程序核对（``verifiedBy="program"``）与模型定位（``modelDesignated``）分开；
    - 缺证/待查项不写成已确认，也不写成已排除。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "09.1"

CATEGORY_LABELS = {
    "missing_pullup": "缺上拉",
    "bad_resistor": "上拉阻值不符",
    "missing_decoupling": "网络级缺去耦",
    "missing_input_capacitor": "输入滤波缺失",
    "insufficient_voltage_derating": "电容耐压不足（有证据）",
    "insufficient_voltage_derating_unknown": "耐压缺规格证据（待查）",
    "insufficient_voltage_derating_conflict": "耐压结论与事实冲突（未确认）",
    "over_voltage_direct_drive": "跨压直连（已确认）",
    "over_voltage_risk_unconfirmed": "跨压风险（证据不足，未确认）",
    "insufficient_evidence": "证据不足（待查）",
    "rejected-action": "被拒动作",
}

PREFLIGHT_LABELS = {
    "not-requested": "未请求动作（仅报告）",
    "passed-readonly": "只读预检通过（**未执行**）",
    "rejected": "预检拒绝（未执行）",
    "empty": "空计划（未执行）",
    "requested-no-plan": "已提出但计划缺失（未执行）",
}

NEXT_STEP = {
    "missing_pullup": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_decoupling": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_input_capacitor": "仅报告或转人工：本底座不自动加输入电容",
    "insufficient_voltage_derating": "转人工核对手册额定耐压后再换料",
    "insufficient_voltage_derating_unknown": "待查：补齐厂家原件（料号/页码/哈希）后再判定",
    "over_voltage_direct_drive": "仅报告或转人工：分压/电平转换不在自动修复范围",
    "over_voltage_risk_unconfirmed": "待查：先补齐两侧供电域与方向证据",
    "insufficient_evidence": "待查：补齐该网供电域或方向证据后再判定",
}

SPEC_STATUS_LABELS = {
    "hit": "命中可核验原件",
    "miss": "库内无此完整料号",
    "conflict": "命中但存在冲突",
    "source-missing": "原件缺失",
    "source-tampered": "原件被改动（哈希不符）",
    "entry-invalid": "条目非法",
    "identity-incomplete": "身份不全（缺完整料号）",
}

RECHECK_STATE_LABELS = {
    "confirmed": "复核后与事实一致（未改变结论）",
    "revised": "复核后修改了结论，且不再与事实冲突",
    "still-conflicting": "复核后仍与事实冲突（保留原文，记未确认）",
    "degraded": "复核未完成（如实降级）",
}


def load_review(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "tools" not in data:
        raise ValueError(f"{path} 不是 09 审查结果（缺 tools）")
    return data


def _val(v) -> str:
    if v is None:
        return "未知"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return "、".join(str(x) for x in v) if v else "（空）"
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _preflight_state(trace: dict, proposal: dict | None, plans: list[dict],
                     fid: str) -> tuple[str, str]:
    if not proposal:
        return "not-requested", ""
    for plan in plans:
        for acc in plan.get("accepted") or []:
            if (acc.get("binding") or {}).get("findingId") == fid:
                if plan.get("rejectedWholePlan"):
                    rej = (plan.get("rejected") or [{}])[0]
                    return "rejected", str(rej.get("reason") or "")
                return "passed-readonly", ""
        for rej in plan.get("rejected") or []:
            if (rej.get("proposal") or {}).get("findingId") == fid:
                return "rejected", str(rej.get("reason") or "")
    if trace.get("refused"):
        ref = trace["refused"]
        return "rejected", str(ref.get("reason") if isinstance(ref, dict) else ref)
    return "requested-no-plan", "动作已提出但预检计划缺失"


def build_report(review: dict, *, origin: str = "09") -> dict:
    """把一次 09 审查结果渲染成统一报告结构（中文与 JSON 同源）。"""
    tools = {t.get("id"): t for t in (review.get("tools") or [])
             if isinstance(t, dict)}
    findings = [f for f in (review.get("findings") or []) if isinstance(f, dict)]
    pending = [p for p in (review.get("pendingFindings") or []) if isinstance(p, dict)]
    rejected = [r for r in (review.get("rejectedFindings") or []) if isinstance(r, dict)]
    proposals = [p for p in (review.get("proposals") or []) if isinstance(p, dict)]
    plans = [p for p in (review.get("validation") or []) if isinstance(p, dict)]
    rechecks = review.get("recheck") or {}
    spec_queries = review.get("specQueries") or []
    items: list[dict] = []

    for fnd in findings:
        fid = fnd.get("id")
        trace = tools.get(fid) or {}
        card = trace.get("facts") or {}
        proposal = next((p for p in proposals if p.get("findingId") == fid), None)
        state, reason = _preflight_state(trace, proposal, plans, fid)
        cat = str(fnd.get("category") or "")
        confirmed = fnd.get("confirmed")
        if confirmed is None:
            confirmed = cat not in ("over_voltage_risk_unconfirmed",
                                    "insufficient_voltage_derating_conflict")
        rc = rechecks.get(fnd.get("net")) or {}
        items.append({
            "kind": "finding",
            "id": fid, "net": fnd.get("net"),
            "designator": fnd.get("designator"), "pin": fnd.get("pin"),
            "category": cat,
            "categoryLabel": CATEGORY_LABELS.get(cat, cat or "未分类"),
            "confirmed": bool(confirmed),
            "evidenceLevel": "confirmed" if confirmed else "unconfirmed",
            "evidence": fnd.get("evidence"),
            "rawFields": card.get("pins") or {},
            "inputFilterPath": fnd.get("inputFilterPath"),
            "firstAnswer": fnd.get("firstAnswer") or trace.get("submission"),
            "finalAnswer": fnd.get("finalAnswer") or trace.get("final"),
            "recheckState": fnd.get("recheck"),
            "recheck": {
                "triggered": rc.get("triggered"),
                "conflictKinds": rc.get("conflictKinds") or [],
                "conflicts": rc.get("conflicts") or [],
                "toolChoice": rc.get("toolChoice"),
                "toolCalls": rc.get("toolCalls") or [],
                "second": rc.get("second"),
                "diverged": rc.get("diverged"),
                "state": rc.get("state"),
                "degradedReason": rc.get("degradedReason"),
            },
            "modelAction": trace.get("action"),
            "programVerified": fnd.get("programVerified"),
            "modelDesignated": fnd.get("modelDesignated"),
            "evidenceConflict": fnd.get("evidenceConflict"),
            "specEvidence": fnd.get("specEvidence") or card.get("specEvidence") or [],
            "values": _values(card),
            "missingFields": card.get("missingFields") or [],
            "proposal": proposal,
            "preflight": state,
            "preflightLabel": PREFLIGHT_LABELS.get(state, state),
            "rejectionReason": reason,
            "executed": False,
            "disposition": fnd.get("disposition"),
            "nextStep": NEXT_STEP.get(cat, "转人工复核"),
            "origin": origin,
        })

    for p in pending:
        fid = p.get("id")
        trace = tools.get(fid) or {}
        card = trace.get("facts") or {}
        cat = str(p.get("category") or "")
        rc = rechecks.get(p.get("net")) or {}
        items.append({
            "kind": "pending",
            "id": fid, "net": p.get("net"),
            "designator": p.get("designator"), "pin": p.get("pin"),
            "category": cat,
            "categoryLabel": CATEGORY_LABELS.get(cat, cat or "未分类"),
            "confirmed": False, "evidenceLevel": "pending",
            "evidence": p.get("evidence"),
            "rawFields": card.get("pins") or {},
            "inputFilterPath": card.get("inputFilterPath", {}).get("state")
                               if isinstance(card.get("inputFilterPath"), dict) else None,
            "firstAnswer": trace.get("submission"),
            "modelVerdict": p.get("modelVerdict"),
            "recheckState": p.get("recheck"),
            "recheck": {"triggered": rc.get("triggered"), "state": rc.get("state"),
                        "toolCalls": rc.get("toolCalls") or []},
            "specQuery": p.get("specQuery"),
            "specEvidence": card.get("specEvidence") or [],
            "specNextStep": p.get("specNextStep"),
            "values": _values(card),
            "missingFields": p.get("missingFields") or card.get("missingFields") or [],
            "proposal": None, "preflight": "not-requested",
            "preflightLabel": PREFLIGHT_LABELS["not-requested"],
            "rejectionReason": "", "executed": False,
            "disposition": p.get("disposition"),
            "nextStep": NEXT_STEP.get(cat, "待查"),
            "origin": origin,
        })

    for r in rejected:
        prop = r.get("proposal") or {}
        at = str(prop.get("at") or "")
        items.append({
            "kind": "rejected",
            "id": prop.get("findingId"),
            "net": r.get("net"),
            "designator": at.split(".")[0] if "." in at else None,
            "pin": at.split(".", 1)[1] if "." in at else None,
            "category": "rejected-action", "categoryLabel": "被拒动作",
            "confirmed": False, "evidenceLevel": "rejected",
            "evidence": prop.get("evidence"),
            "proposal": prop,
            "preflight": "rejected",
            "preflightLabel": PREFLIGHT_LABELS["rejected"],
            "rejectionReason": str(r.get("reason") or ""),
            "executed": False,
            "disposition": f"stage={r.get('stage')}",
            "nextStep": "按拒绝原因修正后重试，或转人工",
            "origin": origin,
        })

    execution = review.get("execution") or {}
    summary = {
        "origin": origin,
        "readOnly": True,
        "executed": bool(execution.get("executed")),
        "executionReason": execution.get("reason"),
        "case": review.get("case"),
        "protocolVersion": review.get("protocolVersion"),
        "finalized": bool(review.get("finalized")),
        "unreviewed": review.get("unreviewed") or [],
        "failures": review.get("failures") or [],
        "confirmedCount": sum(1 for it in items
                              if it["kind"] == "finding" and it["confirmed"]),
        "unconfirmedCount": sum(1 for it in items
                                if it["kind"] == "finding" and not it["confirmed"]),
        "pendingCount": len(pending),
        "rejectedCount": len(rejected),
        "proposalCount": len(proposals),
        "preflightPassed": sum(1 for it in items
                               if it["preflight"] == "passed-readonly"),
        "preflightRejected": sum(1 for it in items if it["preflight"] == "rejected"),
        "recheckCount": review.get("recheckCount"),
        "recheckDiverged": review.get("recheckDiverged"),
        "recheckDegraded": review.get("recheckDegraded"),
        "specQueryCount": review.get("specQueryCount"),
        "seconds": review.get("seconds"),
        "calls": review.get("calls"),
    }
    spec_summary: dict[str, int] = {}
    for q in spec_queries:
        st = str(q.get("status") or "unknown")
        spec_summary[st] = spec_summary.get(st, 0) + 1
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "readonly-review-09",
        "summary": summary,
        "items": items,
        "specQueries": spec_queries,
        "specStatusCounts": spec_summary,
        "counts": {"items": len(items), "findings": len(findings),
                   "pending": len(pending), "rejected": len(rejected),
                   "proposals": len(proposals),
                   "specQueries": len(spec_queries),
                   "structuredConflicts": len(review.get("contradictions") or [])},
    }


def _values(card: dict) -> list[dict]:
    out: list[dict] = []
    for cap in card.get("capacitors") or []:
        if not isinstance(cap, dict):
            continue
        out.append({"ref": cap.get("ref"), "quantity": "capacitance",
                    "value": cap.get("nF"), "unit": "nF",
                    "source": cap.get("nFSource") or "missing",
                    "ratingV": cap.get("ratingV"),
                    "ratingSource": cap.get("ratingSource") or "missing",
                    "otherNets": cap.get("to") or []})
    for res in card.get("resistors") or []:
        if not isinstance(res, dict):
            continue
        out.append({"ref": res.get("ref"), "quantity": "resistance",
                    "value": res.get("ohms"), "unit": "Ω",
                    "source": res.get("ohmsSource") or "missing",
                    "otherNets": res.get("other") or []})
    return out


def _spec_line(q: dict) -> str:
    st = str(q.get("status") or "")
    label = SPEC_STATUS_LABELS.get(st, st)
    bits = [f"第 {q.get('callIndex')} 次调用",
            f"料号 {_val((q.get('identity') or {}).get('manufacturerPart'))}",
            f"厂家 {_val((q.get('identity') or {}).get('manufacturer'))}",
            f"结果 {label}"]
    if q.get("valueV") is not None:
        bits.append(f"额定 {q['valueV']:g} V")
    if q.get("reason"):
        bits.append(f"说明 {q['reason']}")
    return "；".join(bits)


def render_zh(report: dict) -> str:
    s = report["summary"]
    c = report["counts"]
    lines: list[str] = []
    lines.append("# 只读审查报告（09 规格取证与自主复核）")
    lines.append("")
    lines.append("> **本次动作全程只读**：未打开编辑器、未写入任何设计、未生成可执行补丁。"
                 "「只读预检通过」不等于「已执行」。待查与未确认项既不是已确认缺陷，"
                 "也不是已排除项。")
    lines.append("")
    lines.append("## 1　总体状态")
    lines.append("")
    lines.append(f"- 用例：{_val(s.get('case'))}　协议版本：{_val(s.get('protocolVersion'))}")
    lines.append(f"- 审查是否完成：{_val(s['finalized'])}"
                 + (f"；未审网络 {s['unreviewed']}" if s["unreviewed"] else ""))
    lines.append(f"- 已确认 {s['confirmedCount']} 条；未确认 {s['unconfirmedCount']} 条；"
                 f"待查 {s['pendingCount']} 条；被拒动作 {s['rejectedCount']} 条")
    lines.append(f"- 提案 {s['proposalCount']} 条；只读预检通过 {s['preflightPassed']} 条、"
                 f"拒绝 {s['preflightRejected']} 条")
    lines.append(f"- 是否执行写入：{_val(s['executed'])}"
                 + (f"（{s['executionReason']}）" if s.get("executionReason") else ""))
    lines.append(f"- 自主复核：触发 {_val(s.get('recheckCount'))} 次；"
                 f"改变结论 {_val(s.get('recheckDiverged'))} 次；"
                 f"未完成降级 {_val(s.get('recheckDegraded'))} 次")
    lines.append(f"- 规格查询：{_val(s.get('specQueryCount'))} 次；"
                 f"状态分布 {_val(report.get('specStatusCounts'))}")
    lines.append(f"- 模型调用 {_val(s.get('calls'))} 次，耗时 {_val(s.get('seconds'))} 秒")
    if s["failures"]:
        lines.append(f"- 运行失败 {len(s['failures'])} 处：" +
                     "；".join(f"{f.get('net')}: {f.get('reason')}" for f in s["failures"]))
    lines.append("")
    lines.append("## 2　规格查证过程（逐次调用）")
    lines.append("")
    if not report.get("specQueries"):
        lines.append("- 本次没有发生规格查询（本批输入中没有带完整料号的电容）。")
    for q in report.get("specQueries") or []:
        lines.append(f"- {_spec_line(q)}")
    lines.append("")
    lines.append("## 3　逐条结果")
    lines.append("")
    if not report["items"]:
        lines.append("- 本次审查没有任何发现、待查或被拒项。")
    for it in report["items"]:
        head = {"finding": "发现", "pending": "待查", "rejected": "被拒动作"}[it["kind"]]
        lines.append(f"### {it['id'] or '未编号'}　[{head}] {it['categoryLabel']}")
        lines.append("")
        lines.append(f"- 证据等级：{it['evidenceLevel']}"
                     f"（confirmed={_val(it.get('confirmed'))}）")
        lines.append(f"- 网络：{_val(it.get('net'))}　器件：{_val(it.get('designator'))}　"
                     f"脚号：{_val(it.get('pin'))}")
        lines.append(f"- 证据引用：{_val(it.get('evidence'))}")
        if it.get("inputFilterPath"):
            lines.append(f"- 输入滤波路径状态：{it['inputFilterPath']}")
        if it.get("rawFields"):
            pins = it["rawFields"]
            lines.append("- 原始引脚：" +
                         "；".join(f"{at}={_val(pn)}" for at, pn in
                                  sorted(pins.items())))
        if it.get("firstAnswer"):
            lines.append(f"- 模型首答：{_val(it['firstAnswer'])}")
        rc = it.get("recheck") or {}
        if rc.get("triggered"):
            lines.append(f"- 复核触发原因：{_val(rc.get('conflictKinds'))}")
            for conf in rc.get("conflicts") or []:
                lines.append(f"  - 冲突事实（{conf.get('kind')}）："
                             f"{_val(conf.get('facts'))}")
            for call in rc.get("toolCalls") or []:
                lines.append(f"  - 取证件：{call.get('tool')}"
                             f"（对象 {_val(call.get('arg'))}，"
                             f"结果 {'成功' if call.get('ok') else '失败'}，"
                             f"引用 {_val(call.get('reference'))}）")
                if call.get("result") is not None:
                    lines.append(f"    - 返回事实：{_val(call['result'])}")
                if call.get("error"):
                    lines.append(f"    - 错误：{call['error']}")
            if rc.get("second"):
                lines.append(f"- 模型复答：{_val(rc['second'])}")
            if rc.get("diverged") is not None:
                lines.append(f"- 首答与复答是否分歧：{_val(rc['diverged'])}")
            lines.append(f"- 复核状态：{RECHECK_STATE_LABELS.get(rc.get('state'),
                                                              _val(rc.get('state')))}")
            if rc.get("degradedReason"):
                lines.append(f"- 复核降级原因：{rc['degradedReason']}")
        if it.get("finalAnswer") and it.get("firstAnswer") != it.get("finalAnswer"):
            lines.append(f"- 最终采用：{_val(it['finalAnswer'])}（来自复核后的复答）")
        if it.get("modelVerdict"):
            lines.append(f"- 模型原始判断：{it['modelVerdict']}（程序记为待查，未改判）")
        if it.get("modelAction"):
            lines.append(f"- 模型动作选择：{it['modelAction']}")
        if it.get("programVerified"):
            pv = it["programVerified"] or {}
            lines.append(f"- 程序核验对象：{_val(pv.get('ref'))}"
                         f"（引脚 {_val(pv.get('pin'))}）；"
                         f"额定 {_val(pv.get('ratingV'))} V，"
                         f"阈值 {_val(pv.get('thresholdV'))} V"
                         f"（来源 {_val(pv.get('ratingSource'))}；"
                         f"{_val(pv.get('calculation'))}）")
            lines.append("- 模型指定对象：无（模型只给网络级结论）"
                         if it.get("modelDesignated") is None
                         else f"- 模型指定对象：{it['modelDesignated']}")
        if it.get("evidenceConflict"):
            lines.append("- 与事实的冲突：" + _val(it["evidenceConflict"]))
        for row in it.get("specEvidence") or []:
            ver = row.get("verifiable")
            q = row.get("query") or {}
            if ver:
                lines.append(
                    f"- 规格（可核验）：{row['ref']} 额定 {ver.get('valueV')} V"
                    f"（厂家 {_val(ver.get('manufacturer'))}，"
                    f"料号 {_val(ver.get('manufacturerPart'))}，"
                    f"参数 {_val(ver.get('parameterName'))}，"
                    f"条件 {_val(ver.get('conditions'))}，"
                    f"原件 {_val(ver.get('documentId'))}"
                    f" 版本 {_val(ver.get('revision'))}"
                    f" 第 {_val(ver.get('page'))} 页 {_val(ver.get('table'))}，"
                    f"SHA-256 {_val(ver.get('sourceSha256'))}）")
            else:
                lines.append(
                    f"- 规格（缺证）：{row['ref']} 查询结果 "
                    f"{SPEC_STATUS_LABELS.get(str(q.get('status')), _val(q.get('status')))}"
                    f"；{_val(row.get('nextStep'))}")
            comp = row.get("comparison") or {}
            if comp.get("comparable"):
                lines.append(
                    f"  - 项目筛查比较：{comp.get('calculation')} → "
                    f"{'满足' if comp.get('satisfied') else '不满足'}"
                    f"（关系 {comp.get('relation')}；{comp.get('scope')}）")
        vals = it.get("values") or []
        if vals:
            for v in vals:
                extra = ""
                if v.get("quantity") == "capacitance":
                    extra = (f"，耐压 {v['ratingV']} V（来源 {v.get('ratingSource')}）"
                             if v.get("ratingV") is not None
                             else f"，耐压未知（来源 {v.get('ratingSource')}）")
                lines.append(f"- 可核查数值：{v['ref']} {v['quantity']}="
                             f"{_val(v.get('value'))}{v.get('unit') or ''}"
                             f"（来源 {v.get('source')}）{extra}")
        else:
            lines.append("- 可核查数值：模型收到的卡片中没有电阻/电容条目"
                         "（不等于该网在原理图上没有元件）")
        prop = it.get("proposal") or {}
        if prop:
            lines.append(f"- 提案对象：{_val(prop.get('op'))} @ {_val(prop.get('at'))}"
                         f"（网 {_val(prop.get('net'))}）；数值 {_val(prop.get('value'))}；"
                         f"对端 {_val(prop.get('to'))}")
        if it.get("missingFields"):
            lines.append(f"- 缺失字段：{'、'.join(it['missingFields'])}")
        lines.append(f"- 预检：{it.get('preflightLabel')}")
        if it.get("rejectionReason"):
            lines.append(f"- 拒绝原因：{it['rejectionReason']}")
        lines.append(f"- 是否执行：{'已执行' if it.get('executed') else '未执行'}")
        if it.get("disposition"):
            lines.append(f"- 处置：{it['disposition']}")
        lines.append(f"- 下一步：{it.get('nextStep')}")
        lines.append("")
    lines.append("## 4　统计")
    lines.append("")
    lines.append(f"- 逐条 {c['items']} 条（发现 {c['findings']}、待查 {c['pending']}、"
                 f"被拒 {c['rejected']}）；规格查询 {c['specQueries']} 次；"
                 f"结构化冲突 {c['structuredConflicts']} 处")
    return "\n".join(lines) + "\n"


def write_report(review: dict, out_dir: Path, *, stem: str = "report09",
                 origin: str = "09") -> dict:
    """写中文 Markdown 与同源 JSON（两者都由 :func:`build_report` 生成）。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = build_report(review, origin=origin)
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                         encoding="utf-8")
    md_path.write_text(render_zh(report), encoding="utf-8")
    return {"report": report, "json": str(json_path), "markdown": str(md_path)}
