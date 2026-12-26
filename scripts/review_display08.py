# -*- coding: utf-8 -*-
"""08 只读审查报告的展示层修正（R5-2）。

背景
    ``work/src/lce_specguard`` 全部参与冻结配置哈希（``batch08.configuration``），
    已用于正式批次的请求生成；按 R5 要求不得改动冻结模块、不得重跑模型、不得
    把新版伪装成原版。本模块放在``work/scripts``（不参与冻结哈希），只做报告导出：

    1. 耐压子条目的 id 是派生 id（如 ``N8_rating_unknown_C1``、``N1_rating_C3``），
       原 ``review_report08.build_review_report`` 直接按派生 id 查 ``tools`` 得到空
       记录，导致 ``modelRaw``/``values``/``ratingEvidence`` 全空。这里把子条目
       关联到实际父工具记录（``N8``/``N1``），按本网卡片和具体电容取值。
    2. 耐压模型原文必须取父记录的 ``ratingSubmission``（耐压回答），不得用网络
       诊断的 ``submission`` 冒充耐压回答。
    3. 冻结的事实筛查把 ``calculation`` 一律写成 ``>=``，低耐压时会自相矛盾。
       本层不改冻结代码和原始证据，只在报告里按 ratingV 与 thresholdV 重新给出
       真实比较关系（``4V < 4.95V`` / ``10V >= 4.95V`` 及完整算式）。

所有原始请求/响应、review.json、评分与放行结果均保持不变。
"""
from __future__ import annotations

import json
from pathlib import Path

from lce_specguard import review_report08 as base

SCHEMA_VERSION = base.SCHEMA_VERSION
CATEGORY_LABELS = base.CATEGORY_LABELS
PREFLIGHT_LABELS = base.PREFLIGHT_LABELS
NEXT_STEP = base.NEXT_STEP


def load_review(path: Path) -> dict:
    return base.load_review(path)


def _num(v) -> str:
    try:
        return f"{float(v):g}"
    except (TypeError, ValueError):
        return base._val(v)


def _tools(review: dict) -> dict:
    return {t.get("id"): t for t in (review.get("tools") or [])
            if isinstance(t, dict)}


def _parent_trace(fid: str, tools: dict) -> tuple[str | None, dict]:
    """派生耐压 id → 实际父工具记录（最长前缀优先，避免 N1/N10 误配）。"""
    if not fid:
        return None, {}
    if fid in tools:
        return fid, tools[fid]
    for tid in sorted(tools, key=len, reverse=True):
        if fid.startswith(str(tid) + "_rating"):
            return tid, tools[tid]
    return None, {}


def _is_rating_item(fid: str, source: dict | None) -> bool:
    return ("_rating" in str(fid)) or bool(source and source.get("task") == "rating")


def _source_by_id(items: list[dict], fid: str, net: str) -> dict:
    for x in items:
        if x.get("id") == fid and (x.get("net") == net or net is None):
            return x
    return {}


def _enrich_rating_item(item: dict, source: dict, trace: dict, parent: str | None,
                        ratings: dict) -> None:
    card = trace.get("facts") or {}
    rating_card = card.get("ratingEvidence") or {}
    fid = item.get("id")
    designator = item.get("designator")
    net = item.get("net") or (trace.get("result") or {}).get("net")

    # 父记录关联（派生 id 与工具 id 不同时单列，便于追溯）
    item["parentId"] = parent
    if trace.get("ratingSubmission") is not None:
        item["modelRaw"] = trace.get("ratingSubmission")
    elif ratings.get(net) is not None:
        item["modelRaw"] = json.dumps(ratings.get(net), ensure_ascii=False)
    # 耐压模型回答单独留一份，避免和网络诊断原文混用
    item["modelRatingRaw"] = item.get("modelRaw")
    item["modelRating"] = ratings.get(net, item.get("modelRating"))
    if (item.get("kind") == "pending" and source.get("task") == "rating"
            and source.get("modelVerdict") is not None):
        item["modelVerdict"] = source.get("modelVerdict")

    threshold = rating_card.get("thresholdV")
    rail = rating_card.get("railVoltageV")
    factor = None
    if isinstance(threshold, (int, float)) and isinstance(rail, (int, float)) and rail:
        factor = round(float(threshold) / float(rail), 6)

    all_vals = [v for v in base._values(card)
                if isinstance(v, dict) and v.get("quantity") == "capacitance"]
    if not all_vals:
        all_vals = [v for v in base._values(card) if isinstance(v, dict)]
    if designator:
        selected = [v for v in all_vals if v.get("ref") == designator]
        if not selected:
            selected = list(all_vals)
    else:
        selected = list(all_vals)

    missing: list[str] = []
    enriched: list[dict] = []
    for raw in selected:
        v = dict(raw)
        v["net"] = net
        rv = v.get("ratingV")
        v["thresholdV"] = threshold
        v["railVoltageV"] = rail
        if v.get("quantity") == "capacitance":
            if rv is None:
                v["ratingSufficient"] = None
                v["comparison"] = None
                v["ratingFormula"] = None
                ref = v.get("ref") or designator
                if ref:
                    v["ratingMissingFields"] = [f"{ref}.ratingV"]
                    mf = f"{ref}.ratingV"
                    if mf not in missing:
                        missing.append(mf)
                else:
                    v["ratingMissingFields"] = []
            else:
                v["ratingMissingFields"] = []
                if isinstance(threshold, (int, float)):
                    ok = float(rv) >= float(threshold)
                    op = ">=" if ok else "<"
                    v["ratingSufficient"] = ok
                    v["comparison"] = (f"{_num(rv)}V {op} "
                                       f"{_num(threshold)}V")
                    if factor is not None and rail is not None:
                        v["ratingFormula"] = (
                            f"{_num(rv)}V {op} {_num(factor)} x {_num(rail)}V "
                            f"= {_num(threshold)}V")
                    else:
                        v["ratingFormula"] = v["comparison"]
                else:
                    v["ratingSufficient"] = None
                    v["comparison"] = None
                    v["ratingFormula"] = None
        enriched.append(v)
    if selected:
        item["values"] = enriched
        item["missingFields"] = missing

    # ratingEvidence：使用父记录的卡片，按具体电容裁剪 perCapacitor
    rev = dict(rating_card)
    prev = item.get("ratingEvidence") or {}
    for k in ("knownLow", "unknownRating", "modelVerdict"):
        if k in prev and k not in rev:
            rev[k] = prev[k]
    # 冻结事实里的 calculation 一律写 >=；展示层按真实值修正，避免与低耐压判定矛盾
    if isinstance(rev.get("knownLow"), list):
        fixed_low = []
        for entry in rev["knownLow"]:
            if not isinstance(entry, dict):
                fixed_low.append(entry)
                continue
            e2 = dict(entry)
            er = e2.get("ratingV")
            eth = e2.get("thresholdV", threshold)
            if er is not None and isinstance(eth, (int, float)):
                ok = float(er) >= float(eth)
                op = ">=" if ok else "<"
                comp = f"{_num(er)}V {op} {_num(eth)}V"
                formula = (f"{_num(er)}V {op} {_num(factor)} x {_num(rail)}V "
                           f"= {_num(eth)}V") if (factor is not None and rail is not None) else comp
                e2["sufficient"] = ok
                e2["comparison"] = comp
                e2["formula"] = formula
                e2["calculation"] = f"{comp}（{formula}）"
            fixed_low.append(e2)
        rev["knownLow"] = fixed_low
    per = list(rev.get("perCapacitor") or [])
    if designator:
        chosen = [p for p in per if p.get("ref") == designator]
        if chosen:
            per = chosen
    rev["perCapacitor"] = per
    if factor is not None:
        rev.setdefault("deratingFactor", factor)
    item["ratingEvidence"] = rev

    # 修正 programVerified 里的比较关系（冻结事实里的 calculation 一律写了 >=）
    pv = item.get("programVerified")
    if isinstance(pv, dict) and pv:
        pv = dict(pv)
        rv = pv.get("ratingV")
        if rv is None and designator:
            for c in card.get("capacitors") or []:
                if c.get("ref") == designator:
                    rv = c.get("ratingV")
                    break
        th = pv.get("thresholdV", threshold)
        pv["thresholdV"] = th
        if rv is not None and isinstance(th, (int, float)):
            ok = float(rv) >= float(th)
            op = ">=" if ok else "<"
            comp = f"{_num(rv)}V {op} {_num(th)}V"
            formula = (f"{_num(rv)}V {op} {_num(factor)} x {_num(rail)}V "
                       f"= {_num(th)}V") if (factor is not None and rail is not None) else comp
            pv["comparison"] = comp
            pv["formula"] = formula
            pv["calculation"] = f"{comp}（{formula}）"
            pv["ratingSufficient"] = ok
        item["programVerified"] = pv


def build_review_report(review: dict) -> dict:
    """在冻结基础渲染结果上补齐耐压父子关联与真实比较关系。"""
    report = base.build_review_report(review)
    tools = _tools(review)
    ratings = review.get("ratings") or {}
    findings = [f for f in (review.get("findings") or []) if isinstance(f, dict)]
    pending = [p for p in (review.get("pendingFindings") or []) if isinstance(p, dict)]
    for item in report.get("items") or []:
        if item.get("kind") not in ("finding", "pending"):
            continue
        fid = item.get("id")
        sources = findings if item.get("kind") == "finding" else pending
        source = _source_by_id(sources, fid, item.get("net"))
        if not _is_rating_item(fid, source):
            continue
        parent, trace = _parent_trace(str(fid or ""), tools)
        if not trace:
            continue
        _enrich_rating_item(item, source, trace, parent, ratings)
    return report


def render_zh(report: dict) -> str:
    """中文报告渲染（与冻结基础层结构一致，仅补耐压父记录/比较关系）。"""
    s = report["summary"]
    c = report["counts"]
    lines: list[str] = []
    lines.append("# 只读审查报告")
    lines.append("")
    lines.append("> **本次动作**是渲染：未打开编辑器、未执行任何写入。"
                 "预检通过不等于已写入；未确认风险与待查项不计为已确认缺陷。")
    if s.get("sourceIsLive"):
        lines.append(">")
        lines.append(f"> **注意：被渲染的原始记录并非只读运行**——"
                     f"原始 writable={base._val(s.get('sourceWritable'))}、"
                     f"executed={base._val(s.get('sourceExecuted'))}"
                     + (f"、事务状态 {s['executionStatus']}"
                        if s.get("executionStatus") else "")
                     + "。本文件只描述那次运行的记录，不代表本次有写入；"
                       "若要核对写入与撤销事实，请用 `report08.py transaction` 事务回放。")
    lines.append("")
    lines.append("## 1　总体状态")
    lines.append("")
    lines.append(f"- 本次动作：仅渲染（renderOnly={base._val(s.get('renderOnly'))}）")
    lines.append(f"- 原始记录是否可写：{base._val(s.get('sourceWritable'))}")
    lines.append(f"- 原始记录中写接口是否被调用　{base._val(s.get('sourceExecuted'))}"
                 + (f"（事务状态 {s['executionStatus']}）" if s.get("executionStatus") else ""))
    lines.extend(base.operation_lines(report))
    lines.append(f"- 审查是否完成：{base._val(s['finalized'])}"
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
        if it.get("parentId") and it.get("parentId") != it.get("id"):
            lines.append(f"- 父记录：{it['parentId']}")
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
                f"；额定 {base._val(pv.get('ratingV'))}V，阈值 {base._val(pv.get('thresholdV'))}V"
                f"（来源 {pv.get('ratingSource') or '未知'}；{pv.get('calculation') or ''}）")
            lines.append(
                "- 模型指定对象：无（模型只给网络级耐压结论）"
                if it.get("modelDesignated") is None
                else f"- 模型指定对象：{it.get('modelDesignated')}")
        if it.get("evidenceConflict"):
            conf = it["evidenceConflict"]
            lines.append("- 与事实的冲突：" +
                         "；".join(conf if isinstance(conf, list) else [str(conf)]))
        rev = it.get("ratingEvidence") or {}
        for entry in rev.get("perCapacitor") or []:
            if entry.get("ratingV") is None:
                th = entry.get("thresholdV")
                lines.append(
                    f"- 耐压证据缺口：{entry.get('ref')} 的额定值字段缺失"
                    f"（ratingSource={entry.get('ratingSource') or 'missing'}，"
                    f"阈值 {base._val(th)}V）；需补器件手册额定耐压后方可判定")
        vals = it.get("values") or []
        if vals:
            for v in vals:
                extra = ""
                if v.get("quantity") == "capacitance":
                    if v.get("ratingV") is not None:
                        extra = (f"，耐压 {v['ratingV']}V"
                                 f"（来源 {v.get('ratingSource')}）")
                    else:
                        extra = (f"，耐压未知"
                                 f"（来源 {v.get('ratingSource') or 'missing'}）")
                line = (f"- 可核查数值：{v['ref']} {v['quantity']}="
                        f"{base._val(v.get('value'))}{v.get('unit') or ''}"
                        f"（来源 {v.get('source')}）{extra}")
                if v.get("comparison"):
                    line += f"；耐压比较 {v['comparison']}"
                    if v.get("ratingFormula") and v["ratingFormula"] != v["comparison"]:
                        line += f"（{v['ratingFormula']}）"
                elif (v.get("quantity") == "capacitance"
                      and v.get("ratingV") is None and v.get("thresholdV") is not None):
                    line += (f"；阈值 {_num(v['thresholdV'])}V；"
                             f"缺 {v.get('ref')}.ratingV")
                lines.append(line)
        else:
            lines.append("- 可核查数值：模型收到的卡片中没有电阻/电容条目"
                         "（不等于该网在原理图上没有元件，只表示本次卡片未包含）")
        prop = it.get("proposal") or {}
        if prop:
            lines.append(f"- 提案对象：{prop.get('op') or '未知'} @ "
                         f"{prop.get('at') or '未知'}（网 {prop.get('net') or '未知'}）"
                         f"；数值 {base._val(prop.get('value'))}；对端 {base._val(prop.get('to'))}")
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
