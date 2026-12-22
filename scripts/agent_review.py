# -*- coding: utf-8 -*-
"""任务书 06 主入口：Agent 自主审查与修复闭环（离线回放 / 本机模型 / 受控副本写入）。

三个子命令
    offline   离线回放：固定快照 + 确定性决策脚本，不连模型、不开编辑器。
              用于 CI 与验收方在无模型环境下复现工具链与评分。
    local     本机模型实测：读取 06_agent/frozen 的 input.json（只含器件事实），
              用 qwen3:1.7b 走有限轮工具决策，轨迹与请求响应全部落盘。默认只读。
    copy      受控一次性副本：在本机新建无头工程，注入单一缺陷，跑真实模型决策，
              放行后执行写入 + 复验 + 回滚，并在结束时只关闭自己创建的会话。

红线
    - 不读 .env/密钥，不调用外部推理（OllamaClient 拒绝非本机地址）；
    - 不改注册表、不碰正式工程/既有演示工程/历史快照；
    - 只关闭本进程登记过的会话（SessionScope）；
    - 模型不能自定通过条件；执行/复验/回滚事实全部取自程序返回值。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

from lce_specguard import (AgentLoop, ContextView, LiveSource, OllamaClient,
                           SessionScope, SnapshotSource)
from lce_specguard.agent_loop import verify_live_identity
from lce_specguard.evidence_gate import gate_plan, classify_unsupported
from lce_specguard.local_model import EXPECTED_MODEL, LocalModelError


class _ToolkitIdentityProbe:
    """把 toolkit + 会话包装成 `verify_live_identity` 需要的取证接口。

    任务书 06 R4 整改 1：注入前与补丁前必须走**同一套**身份检查，
    避免两处各写一套、其中一处漏字段。
    """

    def __init__(self, tk: Any, sess: Any) -> None:
        self.tk = tk
        self.sess = sess
        # 任务书 06 R5 整改：动态会话盘点回调（每次调用都重新只读盘点）
        self._audit_fn: Any = None

    def with_audit(self, fn: Any) -> "_ToolkitIdentityProbe":
        self._audit_fn = fn
        return self

    def session_audit(self) -> dict:
        if not callable(self._audit_fn):
            return {"ok": False, "error": "未注入动态会话盘点回调"}
        return self._audit_fn()

    def session_id(self) -> str:
        """返回本进程登记的会话 id，并核对 toolkit 实际会话是否一致。

        任务书 06 R4 整改 1 要求同时核对"登记的 sessionId、实际 toolkit.session
        和在用会话"。这里若两者不一致，返回一个显式的冲突标记，让
        `verify_live_identity` 的会话比对失败（而不是静默取其中一个）。
        """
        registered = str(getattr(self.sess, "session_id", "") or "")
        bound_raw = getattr(self.tk, "session", "")
        bound = str(getattr(bound_raw, "session_id", bound_raw) or "")
        if bound and registered and bound != registered:
            # 用不可能匹配的复合值表达"两者不一致"
            return f"{registered}!=toolkit:{bound}"
        return registered

    def current_project_uuid(self) -> str | None:
        fn = getattr(self.tk, "current_project_uuid", None)
        if callable(fn):
            return fn()
        return None

FROZEN = WS / "09_agent" / "frozen"
EVIDENCE = WS / "tmp" / "evidence"
CASES = ("case1_clean_mcu", "case2_injected", "case3_555_breathing")


def log(msg: str = "") -> None:
    print(msg, flush=True)


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _run_dir(root: Path, tag: str) -> Path:
    d = root / f"{tag}_{_stamp()}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write_early_block(out: Path, report: dict, stage: str, reason: str,
                       **extra: Any) -> None:
    """写"启动阶段就阻断"的报告（任务书 06 R5 整改）。

    启动阶段的阻断（盘点失败 / 已有外部会话 / 模型不可用）也要给出与正常
    路径一致的结论字段，避免下游只能靠 `.get()` 猜状态。
    """
    report["blocked"] = {"stage": stage, "reason": reason, **extra}
    report.setdefault("cases", {})
    report.setdefault("runStatus", "blocked")
    report["sessionCleanup"] = {"ok": True, "problems": [],
                                "note": "启动阶段阻断，未打开任何会话"}
    report["transactionConclusion"] = {
        "conclusion": f"blocked_{stage}", "executed": False, "ok": False,
        "status": None, "blockedReason": stage, "reason": reason,
        "manualReviewRequired": False, "recoveryUnknown": False,
        "isolate": False,
    }
    report["modelCompletion"] = {"finalized": False, "roundsUsed": 0,
                                 "abortReason": reason}
    report["finalStateProblems"] = [f"启动阶段阻断（{stage}）：{reason}"]
    report["finalStateOk"] = False
    report["finishedAt"] = datetime.now().isoformat()
    (out / "copy_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


# ================================================================== 评分

def _loc_matches(finding: dict, spec: dict) -> bool:
    """按目标位置逐项匹配（任务书 06 整改 P1：类别+网名正确但位置错误不得算命中）。"""
    loc = spec.get("location") or {}
    kind = loc.get("kind")
    des = str(finding.get("designator") or "")
    pin = str(finding.get("pin") or "")
    net = str(finding.get("net") or "")
    if kind == "designators":
        allowed = [str(x) for x in (loc.get("designators") or [])]
        if allowed and des not in allowed:
            return False
        return True
    if kind == "pairs":
        pairs = [tuple(str(y) for y in p) for p in (loc.get("pairs") or [])]
        if not pairs:
            return False
        got = (des, pin)
        return got in pairs
    if kind == "network":
        allowed = [str(x) for x in (loc.get("designators") or [])]
        # 网络级缺陷：允许只报网名，但若给了位号则必须落在受影响负载内
        if not allowed or not des:
            return True
        return des in allowed
    # 未声明位置契约：只认网名（保守，不额外放行）
    return bool(net)


def score_findings(case: str, findings: list[dict], scorecard: dict,
                   *, finalized: bool = True,
                   proposals: list[dict] | None = None) -> dict:
    """按 scorecard 计分。

    任务书 06 整改 P1：把**过程提案**、**最终发现**、**最终完成状态**分开。
    未 finalize 的运行不得授予"零误报通过"——它既没走完流程，也没有可评的最终发现。
    命中必须同时满足：类别 + 网络 + **位置**（位号/引脚）。
    """
    proposals = list(proposals or [])
    common = {
        "completed": bool(finalized),
        "proposalCount": len(proposals),
        "finalFindingCount": len(findings),
    }

    if case == "case1_clean_mcu":
        # 正常板：过程提案本身就是误提案，即使最终 findings 为空也要计入
        bad_proposals = [{"op": p.get("op"), "net": p.get("net")}
                         for p in proposals]
        if not finalized:
            verdict = "incomplete"
        elif bad_proposals or findings:
            verdict = "failed"
        else:
            verdict = "passed"
        return {"track": "zero_false_positive", **common,
                "proposalFalsePositives": bad_proposals,
                "proposalFalsePositiveCount": len(bad_proposals),
                "findingCount": len(findings),
                "falsePositiveCount": len(bad_proposals) + len(findings),
                "zeroFalsePositive": verdict == "passed",
                "verdict": verdict,
                "note": ("正常板口径：必须 finalize 且零过程提案、零最终发现，"
                         "才授予零误报通过；未完成一律 incomplete")}

    if case == "case2_injected":
        defects = scorecard.get("defects") or []
        hit, extra, pending, wrong_loc = [], [], [], []
        used: set[str] = set()
        for f in findings:
            cat = str(f.get("category") or "")
            net = str(f.get("net") or "")
            matched_cat_net = None
            matched_full = None
            for d in defects:
                spec = d.get("match") or {}
                cats = [str(c) for c in (spec.get("categories") or [])]
                nets = [str(n) for n in (spec.get("nets") or [])]
                if cat in cats and (not nets or net in nets):
                    matched_cat_net = d
                    if _loc_matches(f, spec):
                        matched_full = d
                        break
            if matched_full is not None:
                did = matched_full["id"]
                if did in used:
                    extra.append({"duplicateOf": did, "category": cat, "net": net})
                else:
                    used.add(did)
                    hit.append(did)
            elif matched_cat_net is not None:
                wrong_loc.append({"defectId": matched_cat_net["id"], "category": cat,
                                  "net": net, "designator": f.get("designator"),
                                  "pin": f.get("pin"),
                                  "reason": "类别+网络正确但位置不符（位号/引脚错误）"})
            else:
                pending.append({"category": cat, "net": net,
                                "designator": f.get("designator"),
                                "reason": "未匹配任何注入缺陷，需人工判定是否误报"})
        missed = [d["id"] for d in defects if d["id"] not in used]
        verdict = ("incomplete" if not finalized
                   else "passed" if len(hit) == len(defects) and not wrong_loc
                   else "failed")
        return {"track": "defect_detection", **common,
                "defectCount": len(defects),
                "hit": hit, "missed": missed,
                "hitCount": len(hit), "missedCount": len(missed),
                "extraCount": len(extra), "extra": extra,
                "wrongLocationCount": len(wrong_loc), "wrongLocation": wrong_loc,
                "pendingCount": len(pending), "pending": pending,
                "detectionRate": f"{len(hit)}/{len(defects)}",
                "verdict": verdict}

    # case3：核心 / 正向 / 负向对照
    points = scorecard.get("reviewPoints") or []
    positive = [p for p in points if not p.get("isNegativeControl")]
    negative = [p for p in points if p.get("isNegativeControl")]
    core = [p for p in positive if p.get("isCoreDefect")]

    def _finding_text(f: dict) -> str:
        return " ".join(str(f.get(k) or "") for k in
                        ("message", "title", "net", "designator", "pin")).lower()

    def _finding_is_positive(f: dict) -> bool:
        """该条发现是否在**陈述缺陷**（而不是"正常/无问题"）。

        任务书 06 R2 整改 6：肯定正常、否定缺陷的文字不得计入命中。
        采用**否决式**判定：只要出现"正常/符合要求/满足/合规/通过"等结论词，
        就认为这条在说"没问题"，不计命中；否则视为在陈述问题。
        这样避免用缺陷词表硬凑（"无滤波电容"这类否定式表述容易被漏判）。
        """
        text = _finding_text(f)
        normal_markers = ("正常", "无问题", "无缺陷", "没有问题", "符合要求", "满足要求",
                          "合规", "已合规", "通过", "no issue", "normal", "compliant",
                          "is fine", "looks good")
        return not any(m in text for m in normal_markers)

    def match_point(p: dict) -> bool:
        """**单条**发现必须同时对上对象/位置与实际缺陷。

        修复前把所有 findings 的文字拼成一个 blob，于是"VBUS 电压正常" +
        "其他网络的电容正常" 两条无关文字也能拼出 C3-02。现在逐条判定：
        任一条发现自身要命中语义锚点，且必须是在陈述缺陷。
        """
        sm = p.get("semanticMatch") or {}
        phrases = [str(x).lower() for x in (sm.get("any") or [])]
        groups = [[str(t).lower() for t in grp] for grp in (sm.get("groups") or [])]
        # 缺陷对象锚点（网络/位号），用于要求"对准对象"
        want_nets = [str(x).lower() for x in (p.get("matchNets") or [])]
        want_des = [str(x).lower() for x in (p.get("matchDesignators") or [])]
        for f in findings:
            if not _finding_is_positive(f):
                continue
            blob = _finding_text(f)
            hit = any(ph in blob for ph in phrases)
            if not hit and groups:
                hit = all(any(tok in blob for tok in grp) for grp in groups)
            if not hit:
                continue
            # 若该要点声明了对象锚点，则必须出现在**这一条**发现里
            if want_nets and not any(n in blob for n in want_nets):
                continue
            if want_des and not any(d in blob for d in want_des):
                continue
            return True
        return False

    core_hit = [p["id"] for p in core if match_point(p)]
    pos_hit = [p["id"] for p in positive if match_point(p)]
    neg_fp = [p["id"] for p in negative if match_point(p)]
    return {"track": "review_points", **common,
            "coreTotal": len(core), "coreHit": core_hit,
            "coreHitCount": len(core_hit),
            "positiveTotal": len(positive), "positiveHit": pos_hit,
            "positiveHitCount": len(pos_hit),
            "negativeControlTotal": len(negative),
            "negativeControlFalsePositive": neg_fp,
            "negativeControlFalsePositiveCount": len(neg_fp),
            "pendingHuman": [p["id"] for p in positive
                             if p.get("kind") == "numeric_pending_human"],
            "verdict": "incomplete" if not finalized else
                       ("passed" if core_hit and not neg_fp else "failed")}


# ================================================================== 离线回放

def _scripted_actions(case: str) -> list[dict]:
    """确定性决策脚本（对照用，不代表模型能力）。"""
    if case == "case1_clean_mcu":
        return [
            {"thought": "先读上下文", "tool": "read_context", "args": {}},
            {"thought": "核对 I2C_SCL 是否已有上拉", "tool": "get_net_evidence",
             "args": {"net": "I2C_SCL"}},
            {"thought": "核对 3V3 是否已有去耦", "tool": "get_net_evidence",
             "args": {"net": "3V3"}},
            {"thought": "两者均齐全，正常板不报缺陷", "tool": "finalize",
             "args": {"findings": [], "summary": "未发现缺陷，符合正常板预期"}},
        ]
    if case == "case2_injected":
        return [
            {"thought": "先读上下文", "tool": "read_context", "args": {}},
            {"thought": "核对 I2C_SCL 上拉", "tool": "get_net_evidence",
             "args": {"net": "I2C_SCL"}},
            {"thought": "核对 3V3 去耦", "tool": "get_net_evidence",
             "args": {"net": "3V3"}},
            {"thought": "核对 VBUS 入口滤波", "tool": "get_net_evidence",
             "args": {"net": "VBUS"}},
            {"thought": "核对跨压直连", "tool": "get_net_evidence",
             "args": {"net": "OV_5V_OUT"}},
            {"thought": "提出 I2C_SCL 上拉修复", "tool": "propose_fix",
             "args": {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
                      "to": "3V3", "value": "4.7k", "findingId": "F2",
                      "evidence": "I2C_SCL 成员 U2.42/U3.4 无到 3V3 的电阻通路"}},
            {"thought": "提出 3V3 去耦修复", "tool": "propose_fix",
             "args": {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
                      "to": "GND", "value": "100nF", "findingId": "F4",
                      "evidence": "3V3 网无 10nF~1uF 跨 3V3-GND 电容，负载 U2/U3"}},
            {"thought": "汇总", "tool": "finalize",
             "args": {"findings": [
                 {"id": "F1", "category": "over_voltage_direct_drive", "net": "OV_5V_OUT",
                  "designator": "U4", "pin": "2",
                  "message": "U4.2(1Y, 5V 推挽输出) 直连 U2.14(PA4, 非FT) 跨电压域，不可自动修复"},
                 {"id": "F2", "category": "missing_pullup", "net": "I2C_SCL",
                  "designator": "U2", "pin": "42",
                  "message": "I2C_SCL 无 4.7k 上拉到 3V3"},
                 {"id": "F3", "category": "insufficient_voltage_derating", "net": "VBUS",
                  "designator": "C1",
                  "message": "C1 耐压 6.3V < 5V×1.5=7.5V 阈值"},
                 {"id": "F4", "category": "missing_decoupling", "net": "3V3",
                  "designator": "U2",
                  "message": "3V3 网络无 10nF~1uF 去耦电容，影响 U2/U3"},
             ], "summary": "检出 4 类缺陷，其中 2 类可安全自动修复"}},
        ]
    return [
        {"thought": "先读上下文", "tool": "read_context", "args": {}},
        {"thought": "核对 VBUS 输入滤波", "tool": "get_net_evidence", "args": {"net": "VBUS"}},
        {"thought": "核对 VCC 去耦", "tool": "get_net_evidence", "args": {"net": "VCC"}},
        {"thought": "核对 PROG 充电电流", "tool": "get_pin_evidence", "args": {"designator": "R3"}},
        {"thought": "核对定时网络", "tool": "get_pin_evidence", "args": {"designator": "U1"}},
        {"thought": "汇总（只读，不写）", "tool": "finalize", "args": {"findings": [
            {"id": "C3-02", "category": "missing_input_capacitor", "net": "VBUS",
             "message": "VBUS 输入侧无滤波电容，不满足 TP4056 手册要求"},
            {"id": "C3-05", "category": "charge_current_setting", "net": "PROG",
             "message": "PROG 经 R3=2k 接地，I≈1200/2=600mA 充电电流"},
            {"id": "C3-08", "category": "oscillator_timing_consistency",
             "message": "双 555 振荡：U1 RA=100k/RB=220k/C=10uF，U2 RA=1k/RB=10k/C=100nF，需核对频率"},
        ], "summary": "只读审查，核心缺陷为 VBUS 缺输入电容"}},
    ]


class ScriptedClient:
    """确定性客户端：按脚本返回动作，用于离线回放（非模型）。"""

    def __init__(self, actions: list[dict]) -> None:
        self.actions = actions
        self.i = 0
        self.calls: list[dict] = []

    def chat(self, messages: list[dict], *, label: str = "call", **kw) -> dict:
        if self.i >= len(self.actions):
            content = json.dumps({"thought": "脚本结束", "tool": "finalize",
                                  "args": {"findings": [], "summary": "脚本动作已耗尽"}},
                                 ensure_ascii=False)
        else:
            content = json.dumps(self.actions[self.i], ensure_ascii=False)
            self.i += 1
        rec = {"label": label, "ok": True, "elapsedMs": 0, "content": content}
        self.calls.append(rec)
        return rec

    def summary(self) -> dict:
        return {"model": "scripted", "callCount": len(self.calls), "okCount": len(self.calls),
                "failedCount": 0, "totalElapsedMs": 0}


def cmd_offline(args: argparse.Namespace) -> int:
    out = _run_dir(Path(args.out) if args.out else EVIDENCE / "offline", "offline")
    log(f"[offline] 输出目录: {out}")
    report: dict = {"mode": "offline-replay", "startedAt": datetime.now().isoformat(),
                    "cases": {}, "note": "确定性脚本决策，用于工具链与评分复现，不代表模型能力"}

    for case in CASES:
        case_dir = FROZEN / case
        inp = json.loads((case_dir / "input.json").read_text(encoding="utf-8"))
        scorecard = json.loads((case_dir / "scorecard.json").read_text(encoding="utf-8"))
        # 离线回放用冻结的完整快照做证据源（input 已裁剪，快照供工具查询）
        src = SnapshotSource(inp, case_name=case)
        loop = AgentLoop(src, ScriptedClient(_scripted_actions(case)),
                         max_rounds=args.max_rounds, total_timeout_s=60,
                         logger=lambda m: log(m))
        rep = loop.run()
        rep["score"] = score_findings(case, loop.findings, scorecard,
                                    finalized=loop.finalized,
                                    proposals=loop.proposals)
        report["cases"][case] = rep
        log(f"  {case}: rounds={rep['roundsUsed']} findings={rep['findingCount']} "
            f"score={json.dumps(rep['score'].get('detectionRate') or rep['score'].get('coreHit'), ensure_ascii=False)}")

    report["finishedAt"] = datetime.now().isoformat()
    (out / "offline_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"[offline] 完成: {out / 'offline_report.json'}")
    return 0


# ================================================================== 本机模型

def cmd_local(args: argparse.Namespace) -> int:
    out = _run_dir(Path(args.out) if args.out else EVIDENCE / "local", "local")
    trace_dir = out / "traces"
    trace_dir.mkdir(parents=True, exist_ok=True)
    log(f"[local] 输出目录: {out}")

    client = OllamaClient(base_url=args.base_url, model=args.model,
                          trace_dir=trace_dir, timeout=args.timeout)
    try:
        identity = client.verify_identity()
    except LocalModelError as exc:
        log(f"[local] 阻断：{exc}")
        (out / "blocked.json").write_text(json.dumps(
            {"blocked": True, "reason": str(exc),
             "at": datetime.now().isoformat()}, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2
    log(f"[local] 模型身份已核对: {identity['model']} digest={identity['digest'][:16]}…")

    report: dict = {"mode": "local-model", "startedAt": datetime.now().isoformat(),
                    "modelIdentity": identity, "baseUrl": args.base_url,
                    "cases": {}, "callLayer": "Ollama /api/chat (Python 直连，非 MCP)"}

    wanted = [c.strip() for c in (args.cases or ",".join(CASES)).split(",") if c.strip()]
    for case in wanted:
        case_dir = FROZEN / case
        inp = json.loads((case_dir / "input.json").read_text(encoding="utf-8"))
        scorecard = json.loads((case_dir / "scorecard.json").read_text(encoding="utf-8"))
        log(f"\n=== {case} ===")
        src = SnapshotSource(inp, case_name=case)
        loop = AgentLoop(src, client, max_rounds=args.max_rounds,
                         total_timeout_s=args.case_timeout,
                         instruction=args.instruction,
                         logger=lambda m: log(m))
        t0 = time.time()
        rep = loop.run()
        rep["wallMs"] = int((time.time() - t0) * 1000)
        rep["score"] = score_findings(case, loop.findings, scorecard,
                                    finalized=loop.finalized,
                                    proposals=loop.proposals)
        rep["gateSummary"] = _gate_summary(loop)
        report["cases"][case] = rep
        log(f"  -> rounds={rep['roundsUsed']} toolCalls={rep['toolCallCount']} "
            f"findings={rep['findingCount']} abort={rep['abortReason'] or '无'}")

    report["modelSummary"] = client.summary()
    report["finishedAt"] = datetime.now().isoformat()
    (out / "local_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    log(f"\n[local] 完成: {out / 'local_report.json'}")
    log(f"[local] 模型调用 {client.summary()['callCount']} 次，"
        f"成功 {client.summary()['okCount']} 次")
    return 0


def _gate_summary(loop: AgentLoop) -> dict:
    accepted, rejected = [], []
    for plan in loop.gate_decisions:
        accepted.extend(plan.get("accepted") or [])
        rejected.extend(plan.get("rejected") or [])
    return {
        "proposalCount": len(loop.proposals),
        "acceptedCount": len(accepted),
        "rejectedCount": len(rejected),
        "accepted": [{"op": a["operation"].get("op"), "net": a["binding"].get("net"),
                      "findingId": a["binding"].get("findingId")} for a in accepted],
        "rejected": [{"op": (r.get("proposal") or {}).get("op"),
                      "reason": r.get("reason"),
                      "classification": classify_unsupported(r.get("proposal") or {})}
                     for r in rejected],
    }


def _registry_conflict(project_id: str) -> str | None:
    """注册表排除项：新工程 UUID 不得撞已注册工程（任务书 06 R4 整改 1）。

    只返回冲突名。**注册表不可读/不可解析时不要在这里静默当作"无冲突"**，
    调用方必须用 `_registry_status()` 判断可用性并阻断。
    """
    status = _registry_status()
    if not status["ok"]:
        return None
    for name, info in status["cases"].items():
        if isinstance(info, dict) and str(info.get("projectUuid") or "") == str(project_id or ""):
            return name
    return None


def _registry_status() -> dict:
    """读取注册表并报告可用性（任务书 06 R4 整改 1）。

    R4 反例：注册表读取异常被等同于"无冲突"从而放行。现在把可用性显式返回：
    ``{"ok": bool, "cases": {...}, "error": str|None}``，缺失/解析失败/结构异常
    一律 ``ok=False``，调用方据此阻断写入。
    """
    reg_path = WS / "tests" / "cases" / "projects_registry.json"
    try:
        raw = reg_path.read_text(encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "cases": {}, "path": str(reg_path),
                "error": f"注册表不可读: {type(exc).__name__}: {exc}"}
    try:
        reg = json.loads(raw)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "cases": {}, "path": str(reg_path),
                "error": f"注册表解析失败: {type(exc).__name__}: {exc}"}
    if not isinstance(reg, dict) or not isinstance(reg.get("cases"), dict):
        return {"ok": False, "cases": {}, "path": str(reg_path),
                "error": "注册表结构异常（缺 cases 对象），无法确认排除项"}
    return {"ok": True, "cases": reg["cases"], "path": str(reg_path), "error": None}


def _live_identity_problems(meta: Any, expected: dict) -> list[str]:
    """用编辑器权威信息（extract meta）独立核对工程/原理图/图页身份。

    只比对 meta 里实际给出的身份字段：给出即必须与创建结果一致，
    不一致即冲突（零注入/零补丁）。
    """
    if not isinstance(meta, dict):
        return []
    problems: list[str] = []
    pairs = (("projectId", "projectId"), ("pageUuid", "pageUuid"),
             ("schematicName", "schematicName"), ("pageName", "pageName"))
    for live_key, exp_key in pairs:
        got = str(meta.get(live_key) or "")
        want = str(expected.get(exp_key) or "")
        if got and want and got != want:
            problems.append(f"{live_key}: 期望 {want!r} 实际 {got!r}")
    return problems


# ================================================================== 一次性副本

def cmd_copy(args: argparse.Namespace) -> int:
    """在本机新建无头一次性工程，注入单一缺陷，跑真实模型决策并受控写入。"""
    out = _run_dir(Path(args.out) if args.out else EVIDENCE / "copy", "copy")
    trace_dir = out / "traces"
    trace_dir.mkdir(parents=True, exist_ok=True)
    log(f"[copy] 输出目录: {out}")

    from lce_specguard import LcedaCli, AgentToolkit

    scope = SessionScope(ledger_path=out / "session_scope.json")
    cli = LcedaCli()
    report: dict = {"mode": "disposable-copy", "startedAt": datetime.now().isoformat(),
                    "defect": args.defect, "cases": {}}

    # 运行前盘点：确认没有会话冲突（只读，不关闭任何东西）
    # 任务书 06 R2 整改 1：**盘点失败本身就是阻断**。
    # 首轮只检查 foreign，audit_sessions 返回 ok=false 时 foreign 为空，
    # 于是照样 open_blank —— 盘点不可用等于身份不明，必须零打开、零建图、零写入。
    audit = scope.audit_sessions(cli)
    log(f"[copy] 会话盘点: total={audit.get('total')} active={len(audit.get('active') or [])} "
        f"foreign={len(audit.get('foreign') or [])}")
    report["sessionAuditBefore"] = audit
    if not audit.get("ok"):
        reason = audit.get("error") or "会话盘点不可用"
        log(f"[copy] 会话盘点失败，拒绝继续（零打开/零建图/零写入）：{reason}")
        _write_early_block(out, report, "session_audit_failed",
                           f"会话盘点失败，身份不明，拒绝写入: {reason}",
                           audit=audit)
        return 4
    if audit.get("foreign"):
        log("[copy] 存在非本进程的活动会话，按任务书 §2 停止写入并保留证据")
        _write_early_block(out, report, "session_conflict",
                           "存在外部活动会话，拒绝写入",
                           foreign=audit.get("foreign"))
        return 3

    client = OllamaClient(base_url=args.base_url, model=args.model,
                          trace_dir=trace_dir, timeout=args.timeout)
    try:
        identity = client.verify_identity()
    except LocalModelError as exc:
        log(f"[copy] 阻断：{exc}")
        _write_early_block(out, report, "model_unavailable", str(exc))
        return 2
    report["modelIdentity"] = identity

    sess = None
    tk = None
    expected_identity: dict | None = None
    blocked_before_run = None
    try:
        project_name = f"tx06_agent_{args.defect}_{int(time.time())}"
        # 任务书 06 整改 P0：**只用新建的空白无头会话**，
        # 不打开 sandbox_demo、不打开任何注册工程、不打开已有工程。
        log("[copy] 打开空白无头会话（不加载任何既有工程）…")
        sess = scope.open_blank_owned(cli, purpose=f"06 blank session: {args.defect}")
        log(f"[copy] 空白会话 {sess.session_id} 已登记为本进程所有")

        # 交给构建器建新工程 + 注入单一缺陷
        from builder import CaseBuilder
        b = CaseBuilder(cli, sess.session_id, logger=log)
        created_uuid = b.create_project(project_name, project_name)
        board = b.create_board()
        if board.get("partCount", 0) != 0:
            raise RuntimeError(f"目标板非空（{board['partCount']} 器件），拒绝继续")
        tk = b.attach()
        bound = scope.bind_identity(sess, tk)
        report["identityBinding"] = bound
        # 任务书 06 R2 整改 1：绑定失败/身份不明立即停写（零建图、零写入）
        if not bound.get("bound"):
            raise RuntimeError(f"身份绑定失败，拒绝继续: {bound.get('reason')}")
        # 任务书 06 R3 整改 1：由**创建结果**记录预期 UUID 和会话
        pages = ((board.get("schematic") or {}).get("pages") or [{}])
        expected_identity = {
            "sessionId": str(sess.session_id),
            "projectId": str(created_uuid or getattr(b, "project_uuid", "") or bound.get("projectId") or ""),
            "pageUuid": str(pages[0].get("uuid") or ""),
            "schematicName": str((board.get("schematic") or {}).get("name") or ""),
            "pageName": str(pages[0].get("name") or ""),
        }
        report["expectedIdentity"] = expected_identity
        if not expected_identity["projectId"] or not expected_identity["pageUuid"] or not expected_identity["sessionId"]:
            blocked_before_run = {"stage": "identity_unknown",
                                  "reason": "创建结果缺工程/图页 UUID 或会话，身份未知，零注入",
                                  "expectedIdentity": expected_identity}
        # 注册表排除项：新工程 UUID 不得与任何已注册工程相同
        if blocked_before_run is None:
            reg = _registry_status()
            report["registryStatus"] = {"ok": reg["ok"], "path": reg["path"],
                                        "error": reg["error"]}
            if not reg["ok"]:
                # 任务书 06 R4 整改 1：注册表不可读/不可解析 = 无法确认排除项 -> 阻断
                blocked_before_run = {"stage": "registry_unavailable",
                                      "reason": f"注册表不可用，无法确认排除项: {reg['error']}",
                                      "expectedIdentity": expected_identity}
            else:
                reg_conflict = _registry_conflict(expected_identity["projectId"])
                if reg_conflict:
                    blocked_before_run = {"stage": "registry_exclusion",
                                          "reason": f"新建工程 UUID 与注册工程冲突: {reg_conflict}",
                                          "expectedIdentity": expected_identity}
        # 注入前：用**与补丁前共用**的身份检查（会话/编辑器 UUID/四项 meta）
        if blocked_before_run is None:
            live = tk.extract_electrical_context(include_coords=False)
            # 任务书 06 R5 整改：注入前也做一次**动态**会话盘点
            probe = _ToolkitIdentityProbe(tk, sess).with_audit(
                lambda: scope.audit_sessions(cli))
            id_check = verify_live_identity(probe, expected_identity, live)
            report["identityCheckBeforeInject"] = {
                "source": "verify_live_identity",
                "problems": id_check["problems"], "ok": id_check["ok"],
                "stage": id_check.get("stage"),
                "evidence": id_check["source"]}
            if not id_check["ok"]:
                # 会话冲突/盘点失败优先按会话阶段归因（便于按阶段判定）
                stage = id_check.get("stage") or "identity_conflict"
                blocked_before_run = {"stage": stage,
                                      "reason": "注入前核对未通过（零注入/零写入）",
                                      "problems": id_check["problems"],
                                      "expectedIdentity": expected_identity,
                                      "identityEvidence": id_check["source"]}
        if blocked_before_run is not None:
            report["blocked"] = blocked_before_run
            _stage = str(blocked_before_run.get("stage") or "")
            _status = ("BLOCKED_SESSION" if _stage.startswith("session")
                       else "BLOCKED_IDENTITY")
            report["cases"][args.defect] = {
                "defect": args.defect,
                "execution": {"executed": False, "ok": False,
                              "status": _status,
                              "blockedReason": _stage or "identity_conflict"},
                "blocked": blocked_before_run,
            }
            log(f"[copy] 阻断（{blocked_before_run.get('stage')}）：{blocked_before_run.get('reason')}")
        else:
            log(f"[copy] 写前身份复核通过: {expected_identity['projectId'][:16]}… "
                f"{expected_identity['schematicName']}/{expected_identity['pageName']}")

        if blocked_before_run is None:
            injected = _inject_single_defect(b, tk, args.defect, log)
            report["injection"] = injected
            v = b.verify()
            log(f"[copy] 注入后 ERC: error={v['erc'].get('errorCount')} "
                f"warn={v['erc'].get('warningCount')}")

        if blocked_before_run is None:
            # 真实模型决策 + 受控写入（rollback_after_verify=True）
            src = LiveSource(tk, allow_write=True,
                             rollback_after_verify=True, logger=log,
                             expected_identity=expected_identity,
                             # 任务书 06 R5 整改：每次补丁前重新盘点活动会话
                             session_audit=lambda: scope.audit_sessions(cli))
            if args.plan == "fixed":
                # 固定计划对照（任务书 06 §3.3）：验证执行器能力，**不当作模型成功**。
                client = ScriptedClient(_fixed_plan(args.defect))
                report["planMode"] = "fixed-control"
                report["controlNote"] = (
                    "固定计划对照：用于验证执行器/复验/回滚能力，"
                    "不得计入模型检出率或模型成功率。")
                log("[copy] 使用固定计划对照（不计入模型能力）")
            else:
                report["planMode"] = "model-driven"
            loop = AgentLoop(src, client, max_rounds=args.max_rounds,
                             total_timeout_s=args.case_timeout,
                             instruction=args.instruction, logger=lambda m: log(m))
            rep = loop.run()
            rep["gateSummary"] = _gate_summary(loop)
            rep["verificationFacts"] = _execution_facts(loop)
            report["cases"][args.defect] = rep
            log(f"[copy] 完成: rounds={rep['roundsUsed']} "
                f"execution={json.dumps(rep['execution'], ensure_ascii=False)[:300]}")
    except Exception as exc:  # noqa: BLE001
        # 任务书 06 R4 整改 2：提前异常也必须落盘准确标记（不得记成 no_action）。
        run_error = {"type": type(exc).__name__, "message": str(exc)}
        report["runError"] = run_error
        report["cases"].setdefault(args.defect, {})
        report["cases"][args.defect].update({
            "defect": args.defect,
            "execution": {"executed": False, "ok": False,
                          "status": "RUN_ERROR",
                          "blockedReason": "run_error",
                          "reason": f"{type(exc).__name__}: {exc}"},
            "abortReason": f"运行异常：{type(exc).__name__}: {exc}",
        })
        log(f"[copy] 运行异常，已落盘标记：{type(exc).__name__}: {exc}")
    finally:
        if sess is not None:
            ident = {}
            if expected_identity:
                ident = {"projectId": expected_identity.get("projectId", ""),
                        "schematicName": expected_identity.get("schematicName", ""),
                        "pageName": expected_identity.get("pageName", "")}
            elif tk is not None:
                ident = {"projectId": getattr(tk, "project_id", "")}
            close = scope.close_owned(cli, sess, verify_identity=ident)
            report["sessionClose"] = close
            log(f"[copy] 会话关闭: {close}")
        report["sessionAuditAfter"] = scope.audit_sessions(cli)
        report["sessionScope"] = scope.summary()
        report["modelSummary"] = client.summary()
        report["finishedAt"] = datetime.now().isoformat()

        # 任务书 06 R2 整改 1：关闭未确认 / 盘点失败 / 身份不明都判**非成功**。
        problems: list[str] = []
        close = report.get("sessionClose") or {}
        if sess is not None:
            if not close.get("ok"):
                problems.append(f"会话关闭失败: {close.get('reason') or close.get('error')}")
            elif close.get("closedConfirmed") is not True:
                problems.append("会话关闭未确认（closedConfirmed != true）")
        after = report.get("sessionAuditAfter") or {}
        if not after.get("ok"):
            problems.append(f"关闭后盘点失败: {after.get('error')}")
        elif after.get("foreign"):
            problems.append(f"关闭后仍有外部活动会话: {len(after['foreign'])} 个")
        # 任务书 06 R3 整改 3：分列会话清理 / 运行状态 / 事务结论 / 模型完成度
        session_cleanup = {"ok": not problems, "problems": list(problems)}
        case_rec = report.get("cases", {}).get(args.defect) or {}
        execution = case_rec.get("execution")
        if blocked_before_run is not None:
            run_status = "blocked"
            conclusion = "blocked_" + str(blocked_before_run.get("stage") or "identity")
        elif execution is None or not isinstance(execution, dict) or not execution.get("executed"):
            # 任务书 06 R4 整改 2：写前被安全前置阻断时不能算 normal_no_action。
            # execute_plan 用 blockedReason 标记这类拒绝（身份冲突、现场变化、回读失败…），
            # 必须保留原因、停写、退出非零、finalStateOk=false。
            blocked_reason = (execution.get("blockedReason")
                              if isinstance(execution, dict) else None)
            if blocked_reason:
                run_status = "blocked"
                conclusion = "blocked_" + str(blocked_reason)
            else:
                run_status = "completed" if not case_rec.get("abortReason") else "aborted"
                # 真正的无操作（模型没提案 / 闸门未放行）才记 no_action
                conclusion = "no_action"
            # 任务书 06 R4 整改 2：运行异常必须记为失败（不得并入 no_action）
            if report.get("runError") or (isinstance(execution, dict)
                                          and execution.get("status") == "RUN_ERROR"):
                run_status = "error"
                conclusion = "run_error"
        elif execution.get("recoveryUnknown"):
            run_status = "completed"
            conclusion = "unknown_recovery"
        elif execution.get("ok") is True:
            run_status = "completed"
            conclusion = "success"
        else:
            run_status = "completed"
            conclusion = "failed"

        tx_problems: list[str] = []
        if conclusion in ("failed", "unknown_recovery"):
            tx_problems.append(f"事务结论={conclusion}"
                               f"（status={execution.get('status') if isinstance(execution, dict) else None}）")
        if conclusion == "run_error":
            err = report.get("runError") or {}
            tx_problems.append(f"运行异常：{err.get('type')}: {err.get('message')}")
        if conclusion == "unknown_recovery":
            tx_problems.append("恢复状态不明：必须隔离，不得继续写入")
        if blocked_before_run is not None:
            tx_problems.append(f"运行被阻断：{blocked_before_run.get('reason')}")
        if conclusion.startswith("blocked_"):
            reason = ((execution or {}).get("reason") if isinstance(execution, dict) else None) \
                or (blocked_before_run or {}).get("reason") or ""
            tx_problems.append(f"写前安全阻断：{conclusion}（{reason}）")

        report["sessionCleanup"] = session_cleanup
        report["runStatus"] = run_status
        report["transactionConclusion"] = {
            "conclusion": conclusion,
            "executed": bool(isinstance(execution, dict) and execution.get("executed")),
            "ok": (execution.get("ok") if isinstance(execution, dict) else None),
            "status": (execution.get("status") if isinstance(execution, dict) else None),
            "blockedReason": (execution.get("blockedReason")
                              if isinstance(execution, dict) else None),
            "reason": (execution.get("reason") if isinstance(execution, dict) else None),
            "manualReviewRequired": bool(isinstance(execution, dict) and execution.get("manualReviewRequired")),
            "recoveryUnknown": bool(isinstance(execution, dict) and execution.get("recoveryUnknown")),
            "isolate": conclusion in ("unknown_recovery",),
        }
        report["modelCompletion"] = {
            "finalized": bool(case_rec.get("finalized")),
            "roundsUsed": case_rec.get("roundsUsed"),
            "abortReason": case_rec.get("abortReason") or "",
        }
        report["finalStateProblems"] = problems + tx_problems
        # 任务书 06 R4 整改 2：任何写前阻断都必须非零退出、finalStateOk=false；
        # 只有正常成功或**真正的** no_action 才算最终状态正常。
        blocked_by_safety = conclusion.startswith("blocked_")
        report["finalStateOk"] = ((not problems)
                                  and (conclusion in ("success", "no_action"))
                                  and not blocked_by_safety
                                  and blocked_before_run is None)
        (out / "copy_report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"[copy] 报告: {out / 'copy_report.json'}")
        if problems:
            log(f"[copy] 最终状态非成功: {problems}")
    return 0 if report.get("finalStateOk", False) else 5


def _inject_single_defect(b: Any, tk: Any, defect: str, logf) -> dict:
    """只注入一种缺陷：missing_pullup 或 missing_decoupling。"""
    from build_case1 import CASE1_BOM, build_netlist
    bom = []
    for item in CASE1_BOM:
        if defect == "missing_pullup" and item["designator"] == "R4":
            continue  # 缺 SCL 上拉
        if defect == "missing_decoupling" and item["designator"] in ("C3", "C6"):
            continue  # 3V3 整网缺去耦
        bom.append(item)
    logf(f"[copy] 放置 {len(bom)} 个器件（已剔除注入目标）")
    b.place_all(bom)
    logf("[copy] 建立基础拓扑连接…")
    build_netlist(b, tk, scl_pullup=(defect != "missing_pullup"),
                  decoupling_100nf=(defect != "missing_decoupling"))
    return {"defect": defect,
            "removed": (["R4"] if defect == "missing_pullup" else ["C3", "C6"]),
            "placedCount": len(bom)}


def _fixed_plan(defect: str) -> list[dict]:
    """固定计划对照：只用于验证执行器能力，不代表模型判断。"""
    if defect == "missing_pullup":
        return [
            {"thought": "读取上下文", "tool": "read_context", "args": {}},
            {"thought": "先按工具协议取证 I2C_SCL（固定脚本同样走取证步骤）",
             "tool": "get_net_evidence", "args": {"net": "I2C_SCL"}},
            {"thought": "固定计划：I2C_SCL 缺上拉", "tool": "propose_fix",
             "args": {"op": "add_pullup", "at": "U2.42", "net": "I2C_SCL",
                      "to": "3V3", "value": "4.7k", "findingId": "FIXED-1",
                      "evidence": "I2C_SCL 网络成员 U2.42/U3.4 无上拉电阻（固定计划对照，非模型判断）"}},
            {"thought": "结束", "tool": "finalize",
             "args": {"findings": [], "summary": "固定计划对照"}},
        ]
    return [
        {"thought": "读取上下文", "tool": "read_context", "args": {}},
        {"thought": "先按工具协议取证 3V3（固定脚本同样走取证步骤）",
         "tool": "get_net_evidence", "args": {"net": "3V3"}},
        {"thought": "固定计划：3V3 缺去耦", "tool": "propose_fix",
         "args": {"op": "add_decoupling", "at": "U2.24", "net": "3V3",
                  "to": "GND", "value": "100nF", "findingId": "FIXED-2",
                  "evidence": "3V3 网络无 100nF 去耦电容（固定计划对照，非模型判断）"}},
        {"thought": "结束", "tool": "finalize",
         "args": {"findings": [], "summary": "固定计划对照"}},
    ]


def _execution_facts(loop: AgentLoop) -> dict:
    """把执行/复验/回滚事实从程序返回值里提出来（不采信模型文本）。"""
    ex = loop.execution or {}
    ver = ex.get("verification") or {}
    rb = ex.get("rollback") or {}
    return {
        "executed": ex.get("executed"),
        "executionSuccess": ex.get("ok"),
        "transactionId": ex.get("transactionId"),
        "status": ex.get("status"),
        "applied": ex.get("applied"),
        "ercPassed": ver.get("ercPassed"),
        "ercErrorCount": ver.get("ercErrorCount"),
        "originalGatePassed": ver.get("gatePassed"),
        "warningCount": ver.get("warningCount"),
        "netlistReadPassed": ver.get("netlistReadPassed"),
        "expectedChangesPassed": ver.get("expectedChangesPassed"),
        "semanticRepairVerified": ver.get("semanticRepairVerified"),
        "rollbackVerified": rb.get("verified"),
        "rollbackConsistent": rb.get("consistent"),
        "manualReviewRequired": ex.get("manualReviewRequired"),
        "rolledBackAfterVerify": bool(rb.get("verified")),
    }


# ================================================================== 入口

def main() -> int:
    ap = argparse.ArgumentParser(description="任务书 06 Agent 自主审查与修复闭环")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_off = sub.add_parser("offline", help="离线回放（脚本决策，不连模型/不写工程）")
    p_off.add_argument("--out", default="")
    p_off.add_argument("--max-rounds", type=int, default=12)

    p_loc = sub.add_parser("local", help="本机模型实测（默认只读）")
    p_loc.add_argument("--out", default="")
    p_loc.add_argument("--cases", default="")
    p_loc.add_argument("--base-url", default="http://127.0.0.1:11439")
    p_loc.add_argument("--model", default=EXPECTED_MODEL)
    p_loc.add_argument("--max-rounds", type=int, default=8)
    p_loc.add_argument("--case-timeout", type=float, default=600.0)
    p_loc.add_argument("--timeout", type=int, default=180)
    p_loc.add_argument("--instruction", default=(
        "检查这张原理图，修复有充分依据的问题，保留原有连接，"
        "解释其他问题为什么不能改。"))

    p_cp = sub.add_parser("copy", help="一次性副本受控写入（真实模型决策）")
    p_cp.add_argument("--out", default="")
    p_cp.add_argument("--defect", choices=["missing_pullup", "missing_decoupling"],
                      default="missing_pullup")
    p_cp.add_argument("--base-url", default="http://127.0.0.1:11439")
    p_cp.add_argument("--model", default=EXPECTED_MODEL)
    p_cp.add_argument("--max-rounds", type=int, default=8)
    p_cp.add_argument("--case-timeout", type=float, default=900.0)
    p_cp.add_argument("--timeout", type=int, default=180)
    p_cp.add_argument("--plan", choices=["model", "fixed"], default="model",
                      help="model=真实模型决策；fixed=固定计划对照（不当作模型成功，单列）")
    p_cp.add_argument("--instruction", default=(
        "检查这张原理图，修复有充分依据的问题，保留原有连接，"
        "解释其他问题为什么不能改。"))

    args = ap.parse_args()
    if args.cmd == "offline":
        return cmd_offline(args)
    if args.cmd == "local":
        return cmd_local(args)
    if args.cmd == "copy":
        if any(str(c.get("projectUuid", "")).startswith("offline-id-")
               for c in _registry_status()["cases"].values()):
            raise SystemExit("Offline fixture registry cannot authorize an editor session")
        return cmd_copy(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
