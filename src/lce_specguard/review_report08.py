# -*- coding: utf-8 -*-
"""08 只读审查报告：把一次审查结果（review.json 或新跑的只读审查）渲染成
中文与同源 JSON，与可信操作报告共用同一事实源。

为什么单独一个模块（08_audit_R1 R1-2）
    首版只有 ``report08.py d1|transaction|bundle|selftest``，没有「从冻结 input.json
    直接到中文报告」的入口；把 ``review.json`` 交给 ``bundle`` 会被拒，即使手工包成
    ``records.review`` 也读不到待查项。本模块补上这条路径，并保证：

    - 只读：不导入编辑器/写入面，不调用模型（除非显式 ``--run``，且仍只读）；
    - 逐条列出：网络、器件、脚号、证据、模型原文、可核查数值与单位、
      预检状态、拒绝原因、待查缺字段、下一步；
    - 明确区分「预检通过但未执行」「无提案」「未完成」「已回滚」；
    - 中文与 JSON 同源（都从 :func:`build_review_report` 渲染）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .operation_result import describe

SCHEMA_VERSION = "08.2"

#: 类别 → 中文标签（与 trusted_report 保持一致，含未确认档）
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
}

#: 预检状态 → 中文
PREFLIGHT_LABELS = {
    "not-requested": "未请求动作（仅报告）",
    "passed-readonly": "只读预检通过（未执行）",
    "passed": "预检通过（实际执行结果见操作报告）",
    "rejected": "预检拒绝",
    "empty": "空计划",
}

NEXT_STEP = {
    "missing_pullup": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_decoupling": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_input_capacitor": "仅报告或转人工：本底座不自动加输入电容",
    "insufficient_voltage_derating": "转人工核对手册额定耐压后再换料",
    "insufficient_voltage_derating_unknown": "待查：补齐手册额定耐压证据后再判定",
    "insufficient_voltage_derating_conflict": "待查：复核模型耐压结论与已知额定值事实的冲突",
    "over_voltage_direct_drive": "仅报告或转人工：分压/电平转换不在自动修复范围",
    "over_voltage_risk_unconfirmed": "待查：先补齐两侧供电域与方向证据；补齐前不得称为确认跨压",
    "insufficient_evidence": "待查：补齐该网供电域或方向证据后再判定",
}


def load_review(path: Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "tools" not in data:
        raise ValueError(f"{path} 不是审查结果（缺 tools）")
    return data


def _values(card: dict) -> list[dict]:
    """从模型实际收到的卡片里取可核查数值（带单位与来源）。"""
    out: list[dict] = []
    for cap in card.get("capacitors") or []:
        if not isinstance(cap, dict):
            continue
        nf = cap.get("nF")
        uf = cap.get("uF")
        if nf is None and isinstance(uf, (int, float)):
            nf = float(uf) * 1000.0
        out.append({"ref": cap.get("ref") or cap.get("designator"),
                    "quantity": "capacitance", "value": nf, "unit": "nF",
                    "source": cap.get("nFSource") or
                              ("component-value" if uf is not None else "missing"),
                    "ratingV": cap.get("ratingV"),
                    "ratingSource": cap.get("ratingSource") or
                                    ("missing" if cap.get("ratingV") is None else "property"),
                    "otherNets": cap.get("to") or cap.get("other") or []})
    for res in card.get("resistors") or []:
        if not isinstance(res, dict):
            continue
        out.append({"ref": res.get("ref") or res.get("designator"),
                    "quantity": "resistance", "value": res.get("ohms"), "unit": "Ω",
                    "source": res.get("ohmsSource") or
                              ("component-value" if res.get("ohms") is not None else "missing"),
                    "otherNets": res.get("other") or res.get("to") or []})
    return out


def _refusal(refused) -> str:
    if isinstance(refused, str):
        return refused
    if isinstance(refused, dict):
        return str(refused.get("reason") or refused)
    if isinstance(refused, (list, tuple)):
        if not refused:
            return "预检拒绝（未给出原因）"
        first = refused[0]
        return str(first.get("reason") or first) if isinstance(first, dict) else str(first)
    return str(refused) if refused is not None else ""


def _preflight_state(trace: dict, proposal: dict | None,
                     plans: list[dict], fid: str) -> tuple[str, str]:
    """返回 (状态, 拒绝原因)。区分「预检通过未执行」「拒绝」「未请求」。"""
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
        return "rejected", _refusal(trace["refused"])
    if proposal:
        return "requested-no-plan", "动作已提出但预检计划缺失"
    return "not-requested", ""


def build_review_report(review: dict) -> dict:
    """把 review.json 渲染成统一报告结构（中文与 JSON 同源）。"""
    tools = {t.get("id"): t for t in (review.get("tools") or []) if isinstance(t, dict)}
    findings = [f for f in (review.get("findings") or []) if isinstance(f, dict)]
    pending = [p for p in (review.get("pendingFindings") or []) if isinstance(p, dict)]
    rejected = [r for r in (review.get("rejectedFindings") or []) if isinstance(r, dict)]
    proposals = [p for p in (review.get("proposals") or []) if isinstance(p, dict)]
    plans = [p for p in (review.get("validation") or []) if isinstance(p, dict)]
    ratings = review.get("ratings") or {}
    execution = review.get("execution") or {}
    # executed 只表示已调用接口。异常、部分应用和零应用要分别核对。
    originally_writable = review.get("writable") is True
    called = execution.get("executed")
    originally_executed = called if type(called) is bool else None
    source_is_live = (originally_writable or originally_executed is True
                      or bool(execution.get("status")) or execution.get("applied") is not None)
    raw = review.get("modelFollowup")
    if "modelFollowup" not in review and "operationReport" not in review:
        raw = review.get("followup")  # 旧版原话
    model = raw if isinstance(raw, dict) else None
    mode = review.get("rollbackAfterVerify")
    # 操作结论完全从本次读入的执行记录重算，不采用已缓存的 operationReport。
    operation = (describe(execution, model, rollback_after_verify=mode if type(mode) is bool else None)
                 if source_is_live or model is not None else None)

    items: list[dict] = []
    for i, fnd in enumerate(findings):
        fid = fnd.get("id")
        trace = tools.get(fid) or {}
        card = trace.get("facts") or {}
        proposal = next((p for p in proposals if p.get("findingId") == fid), None)
        state, reason = _preflight_state(trace, proposal, plans, fid)
        if state == "passed-readonly" and source_is_live:
            state = "passed"
        cat = str(fnd.get("category") or "")
        confirmed = fnd.get("confirmed")
        if confirmed is None:
            confirmed = cat != "over_voltage_risk_unconfirmed"
        items.append({
            "index": i, "id": fid, "net": fnd.get("net"),
            "designator": fnd.get("designator"), "pin": fnd.get("pin"),
            "category": cat, "categoryLabel": CATEGORY_LABELS.get(cat, cat or "未分类"),
            "confirmed": bool(confirmed),
            "evidenceLevel": "confirmed" if confirmed else "unconfirmed-risk",
            "domainStatus": fnd.get("domainStatus"),
            "evidence": fnd.get("evidence"),
            "modelRaw": trace.get("submission"),
            "modelRating": ratings.get(fnd.get("net")),
            "modelAction": trace.get("action"),
            "programVerified": fnd.get("programVerified"),
            "modelDesignated": fnd.get("modelDesignated"),
            "evidenceConflict": fnd.get("evidenceConflict"),
            "ratingEvidence": (fnd.get("ratingEvidence")
                               or card.get("ratingEvidence") or {}),
            "values": _values(card),
            "missingFields": card.get("missingFields") or [],
            "proposal": proposal,
            "preflight": state,
            "preflightLabel": PREFLIGHT_LABELS.get(state, state),
            "rejectionReason": reason,
            "disposition": fnd.get("disposition"),
            "nextStep": NEXT_STEP.get(cat, "转人工复核"),
            "kind": "finding",
        })
    for i, p in enumerate(pending):
        fid = p.get("id")
        trace = tools.get(fid) or {}
        card = trace.get("facts") or {}
        cat = str(p.get("category") or "")
        items.append({
            "index": len(findings) + i, "id": fid, "net": p.get("net"),
            "designator": p.get("designator"), "pin": p.get("pin"),
            "category": cat, "categoryLabel": CATEGORY_LABELS.get(cat, cat or "未分类"),
            "confirmed": False, "evidenceLevel": "pending",
            "evidence": p.get("evidence"),
            "modelRaw": trace.get("submission"),
            "modelRating": ratings.get(p.get("net")),
            "modelVerdict": p.get("modelVerdict"),
            "evidenceConflict": p.get("evidenceConflict"),
            "programVerified": p.get("programVerified"),
            "modelDesignated": p.get("modelDesignated"),
            "values": _values(card),
            # R2-4：耐压待查要给出实际电容规格来源（型号/额定值字段），
            # 便于用户知道「缺的是哪份规格证据」。
            "ratingEvidence": (card.get("ratingEvidence") or {}),
            "missingFields": p.get("missingFields") or card.get("missingFields") or [],
            "proposal": None,
            "preflight": "not-requested",
            "preflightLabel": PREFLIGHT_LABELS["not-requested"],
            "rejectionReason": "",
            "disposition": p.get("disposition"),
            "nextStep": NEXT_STEP.get(cat, "待查"),
            "kind": "pending",
        })
    for i, r in enumerate(rejected):
        prop = r.get("proposal") or {}
        items.append({
            "index": len(findings) + len(pending) + i,
            "id": prop.get("findingId"), "net": r.get("net"),
            "designator": (prop.get("at") or "").split(".")[0] or None,
            "pin": (prop.get("at") or "").split(".")[-1] or None,
            "category": "rejected-action",
            "categoryLabel": "被拒动作",
            "confirmed": False, "evidenceLevel": "rejected",
            "evidence": prop.get("evidence"),
            "modelRaw": None, "modelRating": None,
            "values": [], "missingFields": [],
            "proposal": prop,
            "preflight": "rejected",
            "preflightLabel": PREFLIGHT_LABELS["rejected"],
            "rejectionReason": str(r.get("reason") or ""),
            "disposition": f"stage={r.get('stage')}",
            "nextStep": "按拒绝原因修正后重试，或转人工",
            "kind": "rejected",
        })

    summary = {
        # 本次动作：渲染是纯读，永远不改工程
        "readOnly": True,
        "renderOnly": True,
        # 被渲染记录的原始属性（不是本次动作）
        "sourceWritable": originally_writable,
        "sourceExecuted": originally_executed,
        "sourceIsLive": source_is_live,
        "writable": originally_writable,
        "executed": originally_executed,
        "executionStatus": execution.get("status"),
        "finalized": bool(review.get("finalized")),
        "unreviewed": review.get("unreviewed") or [],
        "failures": review.get("failures") or [],
        "proposalCount": len(proposals),
        "preflightPassed": sum(1 for it in items if it["preflight"] == "passed-readonly"),
        "preflightRejected": sum(1 for it in items if it["preflight"] == "rejected"),
        "confirmedCount": sum(1 for it in items if it["kind"] == "finding" and it["confirmed"]),
        "unconfirmedCount": sum(1 for it in items
                                if it["kind"] == "finding" and not it["confirmed"]),
        "pendingCount": len(pending),
        "rejectedCount": len(rejected),
        "seconds": review.get("seconds"),
        "calls": review.get("calls"),
        "protocolVersion": review.get("protocolVersion"),
    }
    counts = {
        "items": len(items),
        "findings": len(findings),
        "pending": len(pending),
        "rejected": len(rejected),
        "proposals": len(proposals),
        "preflightPassed": summary["preflightPassed"],
        "structuredConflicts": len(review.get("contradictions") or []),
        "modelSummaryConflicts": len(operation["conflicts"]) if operation else 0,
    }
    return {"schemaVersion": SCHEMA_VERSION, "kind": "readonly-review",
            "summary": summary, "items": items, "counts": counts,
            "modelFollowup": model, "operationReport": operation}


def operation_lines(report: dict) -> list[str]:
    """中文展示仅使用重新核算的结果，模型原文保留在 JSON 的独立审计字段。"""
    op = report.get("operationReport")
    if not op:
        return []
    action = "转人工复核" if op["effectiveDecision"] == "escalate" else "结束本次操作"
    lines = [f"- 程序核对结果　{op['summary']}", f"- 后续处理　{action}"]
    if op["conflicts"]:
        lines.append(f"- 模型摘要与记录有 {len(op['conflicts'])} 处冲突，详见 JSON 审计字段。")
        lines.extend(f"  - {reason}" for reason in op["conflicts"])
    return lines


def _val(v) -> str:
    if v is None:
        return "未知"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def render_zh(report: dict) -> str:
    s = report["summary"]
    c = report["counts"]
    lines: list[str] = []
    lines.append("# 只读审查报告")
    lines.append("")
    lines.append("> **本次动作**是渲染：未打开编辑器、未执行任何写入。"
                 "预检通过不等于已写入；未确认风险与待查项不计为已确认缺陷。")
    if s.get("sourceIsLive"):
        # R2-2：被渲染的原始运行确实写过，必须说清楚，不能让人误以为「全程没写」
        lines.append(">")
        lines.append(f"> **注意：被渲染的原始记录并非只读运行**——"
                     f"原始 writable={_val(s.get('sourceWritable'))}、"
                     f"executed={_val(s.get('sourceExecuted'))}"
                     + (f"、事务状态 {s['executionStatus']}"
                        if s.get("executionStatus") else "")
                     + "。本文件只描述那次运行的记录，不代表本次有写入；"
                       "若要核对写入与撤销事实，请用 `report08.py transaction` 事务回放。")
    lines.append("")
    lines.append("## 1　总体状态")
    lines.append("")
    lines.append(f"- 本次动作：仅渲染（renderOnly={_val(s.get('renderOnly'))}）")
    lines.append(f"- 原始记录是否可写：{_val(s.get('sourceWritable'))}")
    lines.append(f"- 原始记录中写接口是否被调用　{_val(s.get('sourceExecuted'))}"
                 + (f"（事务状态 {s['executionStatus']}）" if s.get("executionStatus") else ""))
    lines.extend(operation_lines(report))
    lines.append(f"- 审查是否完成：{_val(s['finalized'])}"
                 + (f"；未审网络 {s['unreviewed']}" if s["unreviewed"] else ""))
    lines.append(f"- 已确认缺陷 {s['confirmedCount']} 条；未确认风险 {s['unconfirmedCount']} 条；"
                 f"待查 {s['pendingCount']} 条；被拒动作 {s['rejectedCount']} 条")
    lines.append(f"- 提案 {s['proposalCount']} 条；其中只读预检通过 {s['preflightPassed']} 条、"
                 f"拒绝 {s['preflightRejected']} 条（**预检通过不等于已执行**）")
    if s["failures"]:
        lines.append(f"- 运行失败 {len(s['failures'])} 处：" +
                     "；".join(f"{f.get('net')}: {f.get('reason')}" for f in s["failures"]))
    lines.append("")
    lines.append("## 2　逐条结果")
    lines.append("")
    if not report["items"]:
        lines.append("- 本次审查没有任何发现、待查或被拒项。")
    for it in report["items"]:
        head = {"finding": "发现", "pending": "待查", "rejected": "被拒动作"}[it["kind"]]
        lines.append(f"### {it['id'] or '未编号'}　[{head}] {it['categoryLabel']}")
        lines.append("")
        lines.append(f"- 证据等级：{it['evidenceLevel']}")
        lines.append(f"- 网络：{it.get('net') or '未知'}　器件：{it.get('designator') or '未知'}　"
                     f"脚号：{it.get('pin') or '未知'}")
        lines.append(f"- 证据引用：{it.get('evidence') or '未知'}")
        if it.get("modelRaw"):
            lines.append(f"- 模型原文：{it['modelRaw']}")
        if it.get("modelRating") is not None:
            lines.append(f"- 模型耐压判断：{it['modelRating']}")
        if it.get("modelVerdict"):
            lines.append(f"- 模型原始判断：{it['modelVerdict']}（程序记为待查，未改判）")
        if it.get("modelAction"):
            lines.append(f"- 模型动作选择：{it['modelAction']}")
        if it.get("programVerified"):
            pv = it["programVerified"] or {}
            lines.append(
                f"- 程序核验对象：{pv.get('ref') or '未知'}"
                f"{('（引脚 ' + str(pv.get('pin')) + '）') if pv.get('pin') else ''}"
                f"；额定 {_val(pv.get('ratingV'))}V，阈值 {_val(pv.get('thresholdV'))}V"
                f"（来源 {pv.get('ratingSource') or '未知'}；{pv.get('calculation') or ''}）")
            lines.append(
                "- 模型指定对象：无（模型只给网络级耐压结论）"
                if it.get("modelDesignated") is None
                else f"- 模型指定对象：{it.get('modelDesignated')}")
        if it.get("evidenceConflict"):
            conf = it["evidenceConflict"]
            lines.append("- 与事实的冲突：" +
                         "；".join(conf if isinstance(conf, list) else [str(conf)]))
        # R2-4：耐压待查要说明对应的实际电容规格来源
        rev = it.get("ratingEvidence") or {}
        for entry in rev.get("perCapacitor") or []:
            if entry.get("ratingV") is None:
                lines.append(
                    f"- 耐压证据缺口：{entry.get('ref')} 的额定值字段缺失"
                    f"（ratingSource={entry.get('ratingSource') or 'missing'}，"
                    f"阈值 {_val(entry.get('thresholdV'))}V）；"
                    f"需补器件手册额定耐压后方可判定")
        vals = it.get("values") or []
        if vals:
            for v in vals:
                extra = ""
                if v.get("quantity") == "capacitance":
                    extra = (f"，耐压 {v['ratingV']}V（来源 {v.get('ratingSource')}）"
                             if v.get("ratingV") is not None
                             else f"，耐压未知（来源 {v.get('ratingSource') or 'missing'}）")
                lines.append(f"- 可核查数值：{v['ref']} {v['quantity']}="
                             f"{_val(v.get('value'))}{v.get('unit') or ''}"
                             f"（来源 {v.get('source')}）{extra}")
        else:
            # R2-4：不能笼统写「该网没有阻容」——可能是该网的元件没进这张卡片，
            # 或该网本就只有连接器/IC 引脚。这里如实说明判据来源。
            lines.append("- 可核查数值：模型收到的卡片中没有电阻/电容条目"
                         "（不等于该网在原理图上没有元件，只表示本次卡片未包含）")
        # R2-4：提案对象、数值与对端要单独列，便于核对「预检通过」到底指什么
        prop = it.get("proposal") or {}
        if prop:
            lines.append(f"- 提案对象：{prop.get('op') or '未知'} @ "
                         f"{prop.get('at') or '未知'}（网 {prop.get('net') or '未知'}）"
                         f"；数值 {_val(prop.get('value'))}；对端 {_val(prop.get('to'))}")
        if it.get("missingFields"):
            lines.append(f"- 缺失字段：{'、'.join(it['missingFields'])}")
        lines.append(f"- 预检：{it.get('preflightLabel')}")
        if it.get("rejectionReason"):
            lines.append(f"- 拒绝原因：{it['rejectionReason']}")
        if it.get("disposition"):
            lines.append(f"- 处置：{it['disposition']}")
        lines.append(f"- 下一步：{it.get('nextStep')}")
        lines.append("")
    lines.append("## 3　统计")
    lines.append("")
    lines.append(f"- 逐条 {c['items']} 条（发现 {c['findings']}、待查 {c['pending']}、"
                 f"被拒 {c['rejected']}）；结构化冲突 {c['structuredConflicts']} 处")
    return "\n".join(lines) + "\n"


def write_report(review: dict, out_dir: Path, *, stem: str = "review_report") -> dict:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = build_review_report(review)
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_zh(report), encoding="utf-8")
    return {"report": report, "json": str(json_path), "markdown": str(md_path)}
