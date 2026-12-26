# -*- coding: utf-8 -*-
"""08 可信操作报告：从事务结构化记录生成中文结论与同源 JSON。

设计约束（任务书 08 §3.A）
    1. **只读**：本模块不导入任何编辑器/写入接口，也不提供任何可触发实际写入的
       开关。它只读磁盘上的证据文件并渲染。导入面由 ``tests/test_trusted_report08.py``
       用静态检查锁定。
    2. **宿主给事实**：最终事实（执行了几次、写了什么、验证结果、是否恢复、
       是否关闭）只由结构化记录推导；模型的自然语言摘要只作为审计原文保留，
       与事实矛盾时标冲突，**不能改写**用户结论。
    3. **缺字段即未知**：记录里没有的字段一律输出 ``None`` 并在
       ``unconfirmed`` 里列出「无法确认的字段」，禁止推断成功。
    4. **撤销原因只在有依据时说明**：只有记录里存在明确依据
       （宿主强制 ``rollback_after_verify``、事务状态机、恢复核验）才写原因；
       否则写「记录未给出撤销原因」。
    5. **中文与 JSON 同源**：两者都由同一个 :func:`build` 返回的字典渲染，
       不存在第二套结论来源。

本模块不做的事
    - 不启动、不连接、不操作 EDA；不读写工程文件；
    - 不调用模型；
    - 不把旧证据补造成新证据（缺失字段只报缺失）。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "08.1"

#: 事务状态里代表「验证后已撤销」的终态
ROLLED_BACK = "ROLLED_BACK"
#: 代表「写入已提交、未撤销」
COMMITTED = "COMMITTED"
#: 需要人工介入的终态
MANUAL_REVIEW = "MANUAL_REVIEW"
#: 未落地的终态
REJECTED_STATES = ("REJECTED", "CREATED", "PREFLIGHT")

#: 记录的字段名 → 中文标签（报告用）
FIELD_LABELS = {
    "executed": "是否执行写入",
    "appliedCount": "实际写入条数",
    "status": "事务状态",
    "verification": "验证结果",
    "recovery": "恢复情况",
    "close": "会话关闭",
    "readOnly": "工程只读标记",
    "permissions": "写入授权依据",
    "ercBefore": "写入前 ERC",
    "ercAfter": "写入后 ERC",
    "ercAfterRollback": "撤销后 ERC",
}


# ================================================================ 读取

def _read_json(path: Path) -> dict | list | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_transaction_dir(folder: Path, *, requested_id: str | None = None) -> dict:
    """读一个事务目录（或 D1 现场目录）的全部结构化记录。

    返回 ``{"records": {...}, "files": {相对名: 是否存在}}``。
    缺失的文件记为 ``None``，**不补造**。
    """
    folder = Path(folder)
    records: dict[str, Any] = {}
    files: dict[str, bool] = {}
    for name in ("transaction", "operations", "verification", "rollback", "diff"):
        p = folder / f"{name}.json"
        files[p.name] = p.is_file()
        records[name] = _read_json(p) if p.is_file() else None
    for name in ("before", "after", "rollback"):
        p = folder / f"snapshot_{name}.json"
        files[p.name] = p.is_file()
        records[f"snapshot_{name}"] = _read_json(p) if p.is_file() else None
    # D1 现场目录还带这些（同目录或上级）
    for name, rel in (("initial", "initial.json"), ("copyReport", "copy_report.json"),
                      ("review", "review.json"), ("sessionScope", "session_scope.json")):
        p = folder / rel
        files[rel] = p.is_file()
        records[name] = _read_json(p) if p.is_file() else None
    return {"folder": str(folder), "records": records, "files": files,
            "requestedTransactionId": requested_id}


def load_bundle(path: Path, *, requested_id: str | None = None) -> dict:
    """接受三种输入：事务目录、D1 现场目录、或一份已汇总的 bundle.json。

    ``requested_id`` 是**调用方显式要求核对**的事务 ID。它必须覆盖 bundle 自带的
    ``requestedTransactionId``：早期实现用 ``setdefault``，于是
    ``report08.py bundle <已有 ID 的 bundle> --transaction-id UNRELATED`` 会被静默忽略，
    仍然确认原事务并返回 0。现在显式请求永远优先。
    """
    path = Path(path)
    if path.is_file() and path.suffix.lower() == ".json":
        data = _read_json(path)
        if not isinstance(data, dict):
            raise ValueError(f"无法解析 bundle：{path}")
        if "records" in data:
            data.setdefault("folder", str(path.parent))
            if requested_id is not None:
                data["requestedTransactionId"] = requested_id
                data["requestedTransactionIdSource"] = "cli"
            else:
                data.setdefault("requestedTransactionId", None)
            return data
        raise ValueError(f"{path} 不是 bundle（缺 records）")
    if not path.is_dir():
        raise FileNotFoundError(path)
    return load_transaction_dir(path, requested_id=requested_id)


def load_review(path: Path) -> dict:
    """把一份既有 ``review.json`` 包装成 bundle（离线渲染，不再推理）。

    早期实现要求调用方自己包成 ``records.review``，且 ``report08.py bundle`` 直接
    拒绝 review.json。这里显式支持：只读审查结果 → 可渲染报告。
    """
    path = Path(path)
    data = _read_json(path)
    if not isinstance(data, dict) or "tools" not in data or "findings" not in data:
        raise ValueError(f"{path} 不是审查结果（缺 tools/findings）")
    return {
        "kind": "review-only",
        "folder": str(path.parent),
        "requestedTransactionId": None,
        "records": {"review": data},
        "files": {path.name: True},
        "readOnly": True,
    }


# ================================================================ 推导

def _first(*values):
    """取第一个非 None 值，同时记录来源下标（调用方负责来源列表）。"""
    for i, v in enumerate(values):
        if v is not None:
            return v, i
    return None, -1


class Derivation:
    """把记录推导成事实，同时记下每一项的**证据来源**与**无法确认的字段**。"""

    def __init__(self) -> None:
        self.facts: dict[str, Any] = {}
        self.sources: dict[str, list[str]] = {}
        self.unconfirmed: list[dict] = []
        self.conflicts: list[dict] = []

    def set(self, key: str, value: Any, source: str) -> None:
        self.facts[key] = value
        self.sources.setdefault(key, []).append(source)

    def unknown(self, key: str, why: str, sources: list[str] | None = None) -> None:
        self.facts.setdefault(key, None)
        self.unconfirmed.append({"field": key,
                                 "label": FIELD_LABELS.get(key, key),
                                 "why": why,
                                 "sources": sources or []})

    def conflict(self, key: str, detail: str, sources: list[str]) -> None:
        self.conflicts.append({"field": key,
                               "label": FIELD_LABELS.get(key, key),
                               "detail": detail, "sources": sources})


def derive(bundle: dict) -> Derivation:
    """按事务 ID 与身份核对操作、执行、验证、恢复、关闭。"""
    rec = bundle.get("records") or {}
    tx = rec.get("transaction") or {}
    ver = rec.get("verification") or (tx.get("verification") or {})
    rb = rec.get("rollback") or (tx.get("rollback") or {})
    ops = rec.get("operations")
    diff = rec.get("diff")
    initial = rec.get("initial") or {}
    copy = rec.get("copyReport") or {}
    review = rec.get("review") or {}
    d = Derivation()

    # ---- 事务身份 -------------------------------------------------
    tid = tx.get("transactionId")
    requested = bundle.get("requestedTransactionId")
    if tid:
        d.set("transactionId", tid, "transaction.json")
        if requested and requested != tid:
            d.set("transactionIdConfirmed", False, "请求参数 vs transaction.json")
            d.conflict("transactionId",
                       f"要求核对的事务 ID 是 {requested}，但记录里的事务是 {tid}"
                       f"（串错事务），不能把该记录当作 {requested} 的结果",
                       ["transaction.json", "请求参数"])
            d.unconfirmed.append({
                "field": "transactionIdConfirmed",
                "label": "事务 ID 与请求一致",
                "why": f"请求 {requested}，记录 {tid}：串错事务，需按正确事务重新取证",
                "sources": ["transaction.json", "请求参数"],
            })
        else:
            d.set("transactionIdConfirmed", True, "transaction.json")
    else:
        d.unknown("transactionId", "记录缺少 transactionId", ["transaction.json"])

    # ---- 身份 ------------------------------------------------------
    ident = tx.get("identity") or {}
    identity_keys = ("projectId", "schematicName", "pageName", "pageUuid")
    missing_identity = [k for k in identity_keys if not ident.get(k)]
    if missing_identity:
        d.unknown("identity", f"事务记录缺少身份字段 {missing_identity}", ["transaction.json"])
    else:
        d.set("identity", {k: ident.get(k) for k in identity_keys + ("pcbUuid",)},
              "transaction.json")
        d.set("identityComplete", True, "transaction.json")
    # 交叉核对：快照 / 现场报告 / 会话绑定 三处的身份必须一致
    cross: list[tuple[str, dict]] = []
    for name in ("snapshot_before", "snapshot_after", "snapshot_rollback"):
        snap = rec.get(name) or {}
        if snap.get("identity"):
            cross.append((name, snap["identity"]))
    if copy.get("identity"):
        cross.append(("copy_report.json", copy["identity"]))
    if ident and cross:
        bad = [n for n, x in cross
               if any(x.get(k) and ident.get(k) and x.get(k) != ident.get(k)
                      for k in identity_keys)]
        if bad:
            d.conflict("identity", f"身份在多处记录间不一致：{bad}",
                       ["transaction.json"] + [n for n, _ in cross])
            d.unknown("identityConfirmed", "多处身份记录互相矛盾", bad)
        else:
            d.set("identityConfirmed", True,
                  "transaction.json + " + " + ".join(n for n, _ in cross))
    # R3-2：会话身份也必须一致。事务身份若带 sessionId，就与现场报告的
    # sessionId / bound.sessionId 比对；只改其中一处即视为归属不可信。
    tx_sid = (tx.get("identity") or {}).get("sessionId")
    copy_sid = (copy.get("identity") or {}).get("sessionId")
    bound_sid = (copy.get("bound") or {}).get("sessionId")
    sid_votes = {k: v for k, v in (("transaction", tx_sid),
                                   ("copy_report", copy_sid),
                                   ("bound", bound_sid)) if v}
    if len(set(sid_votes.values())) > 1:
        d.conflict("sessionIdentity",
                   f"会话身份在多处记录间不一致：{sid_votes}",
                   ["transaction.json:identity.sessionId",
                    "copy_report.json:identity.sessionId",
                    "copy_report.json:bound.sessionId"])
        d.unknown("sessionIdentityConfirmed", "会话身份记录互相矛盾",
                  ["transaction.json", "copy_report.json"])
    elif sid_votes:
        d.set("sessionIdentityConfirmed", True, "sessionId 三处一致")
    else:
        d.unknown("sessionIdentityConfirmed",
                  "记录中没有可核对的会话身份", ["transaction.json", "copy_report.json"])

    # ---- 执行（写了几次、写了什么）--------------------------------
    execu = tx.get("execution") or {}
    applied = execu.get("appliedCount")
    if type(applied) is not int or applied < 0:
        applied = None
    success = execu.get("success")
    op_count = len(ops) if isinstance(ops, list) else None
    added = []
    before = rec.get("snapshot_before") or {}
    after = rec.get("snapshot_after") or {}
    if before.get("components") is not None and after.get("components") is not None:
        added = sorted(set(after["components"]) - set(before["components"]))
    if applied is None:
        d.unknown("executed", "记录缺少有效的 execution.appliedCount，无法确认是否真的写过",
                  ["transaction.json"])
    else:
        executed = applied > 0
        d.set("executed", executed, "transaction.json:execution.appliedCount")
        d.set("appliedCount", int(applied), "transaction.json:execution.appliedCount")
        if op_count is not None and int(applied) != op_count:
            d.conflict("appliedCount",
                       f"写入条数 {int(applied)} 与计划操作数 {op_count} 不一致",
                       ["transaction.json", "operations.json"])
        if executed and before.get("components") is not None and after.get("components") is not None:
            if not added and not (diff and diff.get("differences")):
                d.conflict("executed",
                           "记录称已写入，但前后快照没有新增器件（也无差异记录）",
                           ["transaction.json", "snapshot_before.json", "snapshot_after.json"])
        if not executed and added:
            d.conflict("executed",
                       f"记录称未写入，但前后快照出现新增器件 {added}",
                       ["transaction.json", "snapshot_before.json", "snapshot_after.json"])
    if success is not None:
        d.set("executionSuccess", bool(success), "transaction.json:execution.success")

    # 实际写入的对象（从操作与快照两侧给事实）
    written: list[dict] = []
    if isinstance(ops, list):
        for op in ops:
            if not isinstance(op, dict):
                continue
            written.append({"op": op.get("op"), "at": op.get("at"), "net": op.get("net"),
                            "to": op.get("to"), "value": op.get("value")})
        d.set("operations", written, "operations.json")
    else:
        d.unknown("operations", "记录缺少 operations.json，无法确认写入了哪条操作",
                  ["operations.json"])
    if added:
        details = []
        for des in added:
            comp = (after.get("components") or {}).get(des) or {}
            props = comp.get("properties") or {}
            pins = {str(p.get("pinNumber")): p.get("net") for p in comp.get("pins") or []}
            details.append({
                "designator": des,
                "componentName": comp.get("componentName"),
                "footprint": comp.get("footprint"),
                "value": props.get("Value"),
                "pins": pins,
                "source": "snapshot_after.json",
            })
        d.set("addedComponents", details, "snapshot_after.json - snapshot_before.json")

    # ---- 事务状态 --------------------------------------------------
    status = tx.get("status")
    if status:
        d.set("status", status, "transaction.json:status")
    else:
        d.unknown("status", "记录缺少事务状态", ["transaction.json"])

    # ---- 验证 ------------------------------------------------------
    erc = ver.get("erc") or {}
    d.set("verificationPassed", ver.get("passed"), "verification.json:passed")
    d.set("semanticRepairVerified", ver.get("semanticRepairVerified"),
          "verification.json:semanticRepairVerified")
    if erc:
        d.set("ercAfter", {"errorCount": erc.get("errorCount"),
                           "warningCount": erc.get("warningCount"),
                           "gatePassed": erc.get("gatePassed"),
                           "state": erc.get("state")}, "verification.json:erc")
    else:
        d.unknown("ercAfter", "记录缺少写入后 ERC 明细", ["verification.json"])

    # 写入前 ERC：initial.json（现场取证）优先，其次是 copyReport
    init_erc = initial.get("erc") or {}
    if init_erc:
        d.set("ercBefore", {"errorCount": init_erc.get("errorCount"),
                            "warningCount": init_erc.get("warningCount"),
                            "gatePassed": init_erc.get("rawGate"),
                            "state": ("passed" if init_erc.get("passed") else
                                      ("failed" if init_erc.get("passed") is False else None))},
              "initial.json:erc")
    else:
        d.unknown("ercBefore", "记录缺少写入前 ERC 明细（initial.json）", ["initial.json"])

    # 撤销后 ERC：只报记录里真实存在的字段；本版记录只有 state/errorCount
    after_rb = ver.get("ercAfterRollback") or {}
    if after_rb:
        entry = {"errorCount": after_rb.get("errorCount"),
                 "warningCount": after_rb.get("warningCount"),
                 "gatePassed": after_rb.get("gatePassed"),
                 "state": after_rb.get("state")}
        d.set("ercAfterRollback", entry, "verification.json:ercAfterRollback")
        for k in ("warningCount", "gatePassed"):
            if entry.get(k) is None:
                d.unknown(f"ercAfterRollback.{k}",
                          "本版事务记录未保存撤销后的该字段，无法核实（不得用写入前的值代替）",
                          ["verification.json:ercAfterRollback"])
    else:
        d.unknown("ercAfterRollback", "记录缺少撤销后 ERC", ["verification.json"])

    # ---- 恢复 ------------------------------------------------------
    if rb:
        verified = rb.get("verified")
        consistent = rb.get("consistent")
        d.set("recovery", {"attempted": rb.get("attempted"),
                           "executed": rb.get("executed"),
                           "verified": verified,
                           "consistent": consistent,
                           "differences": rb.get("differences"),
                           "identityChanges": rb.get("identityChanges"),
                           "detail": rb.get("detail")}, "rollback.json")
        if type(verified) is not bool or type(consistent) is not bool:
            d.unknown("recovery", "恢复记录缺少 verified/consistent，无法确认是否已恢复",
                      ["rollback.json"])
        elif not (verified and consistent):
            d.set("recoveryConfirmed", False, "rollback.json")
        else:
            # 三态快照逐字节一致才追加确认
            if (before and rec.get("snapshot_rollback")
                    and json.dumps(before, sort_keys=True, ensure_ascii=False)
                    == json.dumps(rec["snapshot_rollback"], sort_keys=True, ensure_ascii=False)):
                d.set("recoveryConfirmed", True,
                      "rollback.json + snapshot_before == snapshot_rollback")
            else:
                d.unknown("recoveryConfirmed",
                          "回滚核验通过，但缺少可与写入前逐字节比对的三态快照",
                          ["rollback.json", "snapshot_before.json", "snapshot_rollback.json"])
    else:
        d.unknown("recovery", "记录缺少回滚记录，无法确认是否已恢复", ["rollback.json"])

    # ---- 关闭 ------------------------------------------------------
    close = copy.get("close") or {}
    if close:
        confirmed = close.get("closedConfirmed")
        d.set("close", {"sessionId": close.get("sessionId"),
                        "confirmedStatus": close.get("confirmedStatus"),
                        "closedConfirmed": confirmed}, "copy_report.json:close")
        if confirmed is True:
            d.set("closeConfirmed", True, "copy_report.json:close.closedConfirmed")
        elif confirmed is False:
            d.set("closeConfirmed", False, "copy_report.json:close.closedConfirmed")
        else:
            d.unknown("closeConfirmed", "关闭记录缺少 closedConfirmed", ["copy_report.json"])
    else:
        d.unknown("close", "记录缺少会话关闭段，无法确认是否已关闭", ["copy_report.json"])

    # ---- 只读标记（保留未知）--------------------------------------
    stages = copy.get("stages") or []
    read_only_seen = []
    for st in stages:
        cur = st.get("current") or {}
        if "readOnly" in cur:
            read_only_seen.append(cur.get("readOnly"))
    if "readOnly" in json.dumps(copy, ensure_ascii=False) and read_only_seen:
        values = set(read_only_seen)
        if len(values) == 1:
            d.set("readOnly", read_only_seen[0], "copy_report.json:stages[].current.readOnly")
            if read_only_seen[0] is None:
                d.unknown("readOnly", "编辑器未返回只读布尔值（readOnly=null），保留为未知",
                          ["copy_report.json:stages[].current.readOnly"])
        else:
            d.conflict("readOnly", f"多处只读标记不一致：{sorted(map(str, values))}",
                       ["copy_report.json"])
            d.unknown("readOnly", "只读标记记录互相矛盾", ["copy_report.json"])
    else:
        d.unknown("readOnly", "记录中没有编辑器只读标记，保留为未知", ["copy_report.json"])

    # ---- 写入授权依据 ---------------------------------------------
    host_mode = bundle.get("hostMode") or {}
    perms = _permission_basis(copy, tx, review, host_mode)
    if perms:
        d.set("permissions", perms, "copy_report.json + transaction.json")
        if perms.get("rollbackModeConflict"):
            d.conflict("permissions", "不同来源对强制回滚开关的记录互相矛盾或格式无效",
                       perms["rollbackModeConflict"])
        if perms.get("rollbackAfterVerifySource"):
            d.sources.setdefault("permissions", []).append(
                str(perms["rollbackAfterVerifySource"]))
    else:
        d.unknown("permissions", "记录中没有可核对的写入授权依据", ["copy_report.json"])

    # ---- 交叉核对：把互斥证据逐字段降级（任务书 08 §3.A / 验收 R1-1）----
    _cross_verify(d, rec)
    return d


def _cross_verify(d: Derivation, rec: dict) -> None:
    """用多处记录互相印证，发现互斥时**只把受影响字段**降为无法确认。

    设计原则（R1-1 要求）：不要全盘拒绝正常 D1，也不要让冲突证据产生肯定结论。
    每条检查只作用于它真正能推翻的那个字段，其余可单独确认的事实保留。
    """
    f = d.facts
    tx = rec.get("transaction") or {}
    copy = rec.get("copyReport") or {}
    rb = rec.get("rollback") or {}
    before = rec.get("snapshot_before")
    after = rec.get("snapshot_after")
    rollback_snap = rec.get("snapshot_rollback")
    ops = rec.get("operations")

    def demote(field: str, why: str, sources: list[str]) -> None:
        """把某个已给出的肯定事实降为未知，并记录冲突（保留原值供审计）。"""
        if field in f and f[field] is not None:
            d.conflicts.append({"field": field, "label": FIELD_LABELS.get(field, field),
                                "detail": why, "sources": sources,
                                "previousValue": f[field]})
        f[field] = None
        d.unconfirmed.append({"field": field, "label": FIELD_LABELS.get(field, field),
                              "why": why, "sources": sources})

    # ---- 1. 事务 ID：现场报告里的执行事务必须与事务记录一致 ----
    execu = tx.get("execution") or {}
    copy_tx = (copy.get("execution") or {}).get("transactionId")
    review_tx = ((rec.get("review") or {}).get("execution") or {}).get("transactionId")
    tx_id = tx.get("transactionId")
    if tx_id and any(value and value != tx_id for value in
                     (copy_tx, review_tx, execu.get("transactionId"))):
        demote("transactionIdConfirmed",
               "现场报告或执行记录与事务文件的事务 ID 不一致（串错事务）",
               ["copy_report.json:execution.transactionId", "review.json:execution.transactionId",
                "transaction.json"])

    # ---- 2. 关闭：会话必须是**实际绑定的那一个**，且状态为已关闭 ----
    # R3-2：不能只看「是否属于任一自有会话」。必须三方一致：
    #   实际绑定（bound/identity） == 关闭回执 sessionId == 台账里那条且 closed=True
    close = copy.get("close") or {}
    scope = rec.get("sessionScope") or {}
    ledger = {o.get("sessionId"): o for o in (scope.get("owned") or [])
              if o.get("sessionId")}
    owned = set(ledger)
    sid = close.get("sessionId")
    status_text = str(close.get("confirmedStatus") or "").lower()
    # 实际绑定的会话：优先 copy_report.bound，其次事务身份
    bound_sid = ((copy.get("bound") or {}).get("sessionId")
                 or (copy.get("identity") or {}).get("sessionId")
                 or (tx.get("identity") or {}).get("sessionId"))
    if close:
        problems = []
        if not sid:
            problems.append("关闭记录缺少 sessionId，无法确认关的是哪个会话")
        if not status_text:
            problems.append("关闭记录缺少 confirmedStatus，无法确认关闭结果")
        elif status_text != "closed":
            problems.append(f"关闭回执状态为 {close.get('confirmedStatus')!r}，不是 closed")
        if not owned:
            problems.append("会话台账没有本进程登记的任何会话，关闭无法归属")
        else:
            # (a) 关闭的会话必须就是实际绑定的那个
            if bound_sid and sid and sid != bound_sid:
                problems.append(
                    f"关闭的会话 {sid} 不是本次实际绑定的会话 {bound_sid}（错认归属）")
            # (b) 该会话在台账里必须存在且标记为已关闭
            entry = ledger.get(sid) if sid else None
            if sid and entry is None:
                problems.append(f"关闭的会话 {sid} 不在本进程登记的会话 {sorted(owned)} 中")
            elif entry is not None and entry.get("closed") is not True:
                problems.append(
                    f"台账里会话 {sid} 的 closed={entry.get('closed')!r}，不是已关闭")
        if close.get("closedConfirmed") is False:
            problems.append("关闭记录明确写 closedConfirmed=false")
        if problems:
            demote("closeConfirmed", "；".join(problems),
                   ["copy_report.json:close", "session_scope.json:owned",
                    "copy_report.json:bound"])

    # ---- 3. 恢复：executed=false 或仍有差异时不得称恢复一致 ----
    if rb:
        if rb.get("executed") is False:
            demote("recoveryConfirmed",
                   "回滚记录 executed=false：撤销并未真正执行，不能称已恢复",
                   ["rollback.json:executed"])
        diffs = rb.get("differences")
        if diffs:
            demote("recoveryConfirmed",
                   f"回滚记录仍有差异 {diffs}，不能称恢复一致",
                   ["rollback.json:differences"])
        if rb.get("verified") is False or rb.get("consistent") is False:
            demote("recoveryConfirmed",
                   "回滚记录 verified/consistent 为 false",
                   ["rollback.json"])

    # ---- 3b. 同一事实的多份记录必须互相印证（R2-2）----
    # 外部 rollback.json 与事务内嵌 transaction.rollback 是同一件事的两份记录；
    # 只改其中一份就必须降级，不能因为「另一份没动」就继续称恢复一致。
    embedded_rb = (tx.get("rollback") or {})
    if rb and embedded_rb:
        for key in ("executed", "verified", "consistent"):
            a, b = rb.get(key), embedded_rb.get(key)
            if a is not None and b is not None and a != b:
                demote("recoveryConfirmed",
                       f"外部回滚记录 {key}={a!r} 与事务内嵌记录 {key}={b!r} 互相矛盾",
                       ["rollback.json", "transaction.json:rollback"])
                break
    # 外部 rollback.json 缺失、只剩事务内嵌段：恢复只来自单份自报，
    # 不能称为「经独立核验的恢复一致」（R2-2）。
    if not rb and embedded_rb and f.get("recoveryConfirmed") is True:
        demote("recoveryConfirmed",
               "缺少独立 rollback.json，恢复仅来自事务内嵌段自报，未经第二份记录核验",
               ["rollback.json(缺失)", "transaction.json:rollback"])
    if rb and not embedded_rb and rb.get("verified") is not None:
        # 外部记录独有、事务内嵌缺失：可保留其自报内容，但不能称为核验成功
        d.unconfirmed.append({
            "field": "recoveryIndependentlyVerified",
            "label": "恢复是否经第二份记录印证",
            "why": "事务记录内没有内嵌回滚段，恢复只来自单份 rollback.json 自报",
            "sources": ["rollback.json", "transaction.json"]})

    # ---- 3c. 验证结论必须与它自己的 ERC 数字相容（R2-2）----
    # 只把 verification.erc.errorCount 改成 8、其余不动时，早期仍显示验证通过。
    ver = rec.get("verification") or (tx.get("verification") or {})
    ver_erc = ver.get("erc") or {}
    err_count = ver_erc.get("errorCount")
    if isinstance(err_count, int):
        if err_count > 0 and f.get("verificationPassed") is True:
            demote("verificationPassed",
                   f"验证记录自称通过，但其 ERC errorCount={err_count}（>0）",
                   ["verification.json:passed", "verification.json:erc.errorCount"])
        # ercPassed 与 errorCount 也必须相容
        if ver.get("ercPassed") is True and err_count > 0:
            demote("verificationPassed",
                   f"ercPassed=true 但 errorCount={err_count}，两者矛盾",
                   ["verification.json:ercPassed", "verification.json:erc.errorCount"])

    # ---- 4. 终态与「已撤销」互斥 ----
    status = tx.get("status")
    if status != ROLLED_BACK and f.get("recoveryConfirmed") is True:
        demote("recoveryConfirmed",
               f"事务状态为 {status}，缺少 ROLLED_BACK 终态，不能确认已撤销恢复",
               ["transaction.json:status", "rollback.json"])
    if status == COMMITTED:
        # 已提交与「没有保留补丁」互斥：保留字段也要降级
        f["patchRetained"] = True

    # ---- 5. 写入次数与快照互斥 ----
    if f.get("executed") is False and before and after:
        added = sorted(set(after.get("components") or {})
                       - set(before.get("components") or {}))
        if added:
            demote("executed",
                   f"记录称未写入，但写后快照新增 {added}",
                   ["transaction.json:execution", "snapshot_after.json"])

    # ---- 6. 写后快照缺失：不能给出完整成功结论 ----
    if f.get("executed") is True and after is None:
        d.unconfirmed.append({
            "field": "addedComponents", "label": "实际新增器件",
            "why": "缺少写后快照，无法核对实际写入了什么",
            "sources": ["snapshot_after.json"]})
        d.conflicts.append({
            "field": "executed", "label": FIELD_LABELS["executed"],
            "detail": "记录称已写入，但缺少写后快照，无法核对写入内容",
            "sources": ["snapshot_after.json"], "previousValue": f.get("executed")})

    # ---- 7. 操作与快照互斥：计划写的网络/数值必须能在快照里对上 ----
    if isinstance(ops, list) and before and after:
        for op in ops:
            if not isinstance(op, dict):
                continue
            net = op.get("net")
            at = op.get("at")
            if not net or not at:
                continue
            new_members = set((after.get("nets") or {}).get(net) or [])
            old_members = set((before.get("nets") or {}).get(net) or [])
            if not (new_members - old_members):
                demote("operations",
                       f"操作声称在 {net} 上写入，但写后快照该网没有新增端点",
                       ["operations.json", "snapshot_before.json", "snapshot_after.json"])
                break

    # ---- 7b. 操作三要素必须与快照逐项对上（R2-2）----
    # 只改操作值 5.1k、只改对端 VBUS、只改锚点 Z99.42 时，早期都不报冲突。
    # 这里用「写后快照新增了哪些器件/端点」这一独立证据反查操作声明。
    if isinstance(ops, list) and before is not None and after is not None:
        added_names = sorted(set(after.get("components") or {})
                             - set(before.get("components") or {}))
        for op in ops:
            if not isinstance(op, dict):
                continue
            at = str(op.get("at") or "")
            net = str(op.get("net") or "")
            to = str(op.get("to") or "")
            value = op.get("value")
            # (a) 锚点必须真实存在：写前或写后快照里能找到该器件
            des = at.split(".", 1)[0] if "." in at else ""
            known = set((before.get("components") or {})) | set(
                (after.get("components") or {})) | set(added_names)
            if des and des not in known:
                demote("operations",
                       f"操作锚点 {at!r} 的器件 {des!r} 不在任何快照中（锚点不可核）",
                       ["operations.json:at", "snapshot_before.json", "snapshot_after.json"])
                break
            # (b) 锚点必须是本网成员（写前或写后任一成立即可）
            old_members = set((before.get("nets") or {}).get(net) or [])
            new_members = set((after.get("nets") or {}).get(net) or [])
            if at and at not in old_members and at not in new_members:
                demote("operations",
                       f"操作锚点 {at!r} 既不在写前也不在写后快照的 {net!r} 网中",
                       ["operations.json", "snapshot_*.json:nets"])
                break
            # (c) 对端网必须出现在新增端点里（新增器件同时接两端）
            if to and added_names:
                peer_hits = [d_ for d_ in added_names
                             if any(str(p.get("net")) == to
                                    for p in ((after.get("components") or {})
                                              .get(d_, {}).get("pins") or []))]
                if not peer_hits:
                    demote("operations",
                           f"操作声称对端为 {to!r}，但写后快照没有新增器件接到该网",
                           ["operations.json:to", "snapshot_after.json:nets"])
                    break
            # (d) 数值必须与该新增器件的实际 Value 一致
            if value and added_names:
                actual = []
                for d_ in added_names:
                    props = (after.get("components") or {}).get(d_, {}).get("properties") or {}
                    actual.append(str(props.get("Value") or ""))
                if actual and not any(_value_matches(value, a) for a in actual):
                    demote("operations",
                           f"操作声称数值 {value!r}，但写后快照新增器件的实际值为 {actual}",
                           ["operations.json:value", "snapshot_after.json:components"])
                    break

    # ---- 8. 三态快照：回滚快照必须与写前快照一致 ----
    if rollback_snap is not None and before is not None:
        same = (json.dumps(before, sort_keys=True, ensure_ascii=False)
                == json.dumps(rollback_snap, sort_keys=True, ensure_ascii=False))
        if not same and f.get("recoveryConfirmed") is True:
            demote("recoveryConfirmed",
                   "回滚快照与写前快照不一致（被改动过）",
                   ["snapshot_before.json", "snapshot_rollback.json"])

    # ---- 9. 身份冲突会连累依赖该快照的结论 ----
    # 写后快照的工程 UUID 被换掉时，这份快照已不能作为「写入了什么」的依据，
    # 因此恢复一致与验证通过都必须降级——它们都以同一份快照为证据。
    if d.facts.get("identityConfirmed") is None and any(
            c["field"] == "identity" for c in d.conflicts):
        for field in ("recoveryConfirmed", "verificationPassed", "addedComponents"):
            if f.get(field) is not None:
                demote(field,
                       "快照身份与事务身份不一致，依赖该快照的结论不能成立",
                       ["transaction.json:identity", "snapshot_*.json:identity"])

    # ---- 9b. 事务归属不明时，不得把写入/验证/恢复/关闭归给目标事务 ----
    # R3-2：other_tx（现场执行 ID 变成别的）与 no_tx（缺事务 ID）都必须
    # 阻止「目标事务已写、通过、撤销、恢复、关闭」这类归属结论。
    tid_state = d.facts.get("transactionIdConfirmed")
    tx_missing = "transactionId" in {
        u["field"] for u in d.unconfirmed if u["field"] == "transactionId"}
    if tid_state is False:
        # 串错事务的原始数据留在证据包中，避免把其他事务的结果归给请求方。
        for field in ("executed", "appliedCount", "addedComponents", "verificationPassed",
                      "recoveryConfirmed", "closeConfirmed", "patchRetained"):
            f[field] = None
        f["attributionConfirmed"] = False
    elif tid_state is None:
        why = ("事务 ID 缺失，无法确认这些事实属于哪个事务"
               if tx_missing else
               "事务归属存在冲突（现场执行 ID 与事务文件不一致），不能把事实归给目标事务")
        for field in ("executed", "appliedCount", "addedComponents",
                      "verificationPassed", "recoveryConfirmed", "closeConfirmed"):
            if f.get(field) is not None:
                demote(field, why,
                       ["transaction.json:transactionId",
                        "copy_report.json:execution.transactionId"])
        f["attributionConfirmed"] = False
    elif tid_state is True:
        f["attributionConfirmed"] = True

    # ---- 9c. 会话归属冲突同样连累关闭结论 ----
    if d.facts.get("sessionIdentityConfirmed") is None and any(
            c["field"] == "sessionIdentity" for c in d.conflicts):
        if f.get("closeConfirmed") is not None:
            demote("closeConfirmed",
                   "会话身份在多处记录间不一致，关闭归属不能成立",
                   ["transaction.json:identity.sessionId",
                    "copy_report.json:bound.sessionId"])

    # ---- 9d. 缺写后快照：不得把新增对象核验写成已完成 ----
    if rec.get("snapshot_after") is None and f.get("executed") is True:
        f["addedComponentsVerified"] = False
        d.unconfirmed.append({
            "field": "addedComponentsVerified",
            "label": "新增对象是否经快照核验",
            "why": "缺少写后快照，无法核对新增图元；不得表述为「已全部撤销」",
            "sources": ["snapshot_after.json(缺失)"]})
        if f.get("recoveryConfirmed") is not None:
            demote("recoveryConfirmed",
                   "缺少写后快照，无法证明撤销的正是本次新增对象",
                   ["snapshot_after.json(缺失)"])

    # ---- 10. 模型摘要冲突与结构化冲突分开计数 ----
    # 早期实现把两者混在 counts.conflicts 里，于是「有两处摘要冲突却显示冲突 0」。
    # 这里只做标记，具体计数在 build() 里分列。


def _value_matches(claimed: Any, actual: Any) -> bool:
    """比较操作声明值与快照实际值，容忍单位写法差异（4.7k ≡ 4700 ≡ 4.7kΩ）。"""
    def norm(v: Any) -> str:
        s = str(v or "").strip().lower().replace("ω", "").replace("Ω".lower(), "")
        s = s.replace("ohm", "").replace("Ω", "").replace(" ", "")
        if s.endswith("k") and s[:-1].replace(".", "", 1).isdigit():
            return f"{float(s[:-1]) * 1000:g}"
        if s.endswith("nf") and s[:-2].replace(".", "", 1).isdigit():
            return f"{float(s[:-2]):g}nf"
        if s.endswith("uf") and s[:-2].replace(".", "", 1).isdigit():
            return f"{float(s[:-2]) * 1000:g}nf"
        return s

    return bool(claimed) and norm(claimed) == norm(actual)


def _permission_basis(copy: dict, tx: dict, review: dict,
                      host_mode: dict | None = None) -> dict | None:
    """收集**记录里实际存在**的授权依据；不臆造授权。"""
    out: dict[str, Any] = {}
    bound = copy.get("bound") or {}
    if bound:
        out["sessionBound"] = bound.get("bound")
        out["boundProjectId"] = bound.get("projectId")
    pre = copy.get("preInjection") or {}
    if pre:
        out["identityCheckOk"] = pre.get("ok")
    exclusions = None
    for st in copy.get("stages") or []:
        if isinstance(st, dict) and st.get("exclusions"):
            exclusions = st["exclusions"]
    if exclusions:
        out["registryExcluded"] = exclusions.get("excluded")
        out["registrySHA"] = exclusions.get("registrySHA")
        out["readOnlyExcluded"] = exclusions.get("readOnlyExcluded")
    init = copy.get("initialization") or {}
    if init:
        out["disposableCopy"] = True
        out["removedForInjection"] = init.get("removed")
    before = copy.get("before") or {}
    if before:
        out["exclusiveBeforeStart"] = bool(before.get("ok") and not before.get("active"))
    execution = review.get("execution") or {}
    if "executed" in execution:
        out["modelProposalExecuted"] = execution.get("executed")
    # 宿主强制回滚开关：先看记录本身，再看宿主入口源码（后者是文件证据，带哈希）
    modes = {f"{name}:{key}": src[key]
             for name, src in (("transaction.json", tx), ("review.json", review),
                               ("review.json:execution", execution))
             for key in ("rollbackAfterVerify", "rollback_after_verify")
             if src.get(key) is not None}
    if modes:
        values = list(modes.values())
        if all(type(v) is bool and v is values[0] for v in values):
            out["rollbackAfterVerify"] = values[0]
            out["rollbackAfterVerifySource"] = " / ".join(modes)
        else:
            out["rollbackModeConflict"] = list(modes)
    elif host_mode and type(host_mode.get("rollbackAfterVerify")) is bool:
        out["rollbackAfterVerify"] = host_mode["rollbackAfterVerify"]
        out["rollbackAfterVerifySource"] = host_mode.get("source")
        out["rollbackAfterVerifyEvidence"] = host_mode.get("evidence")
    return out or None


#: 07 唯一的真实写入口（相对仓库根）。它固定以「验证后回滚」模式执行，
#: 这是撤销原因的文件级依据；事务记录本身没有保存该开关。
HOST_WRITE_ENTRY = "07_agent/work/scripts/copy07.py"


def host_mode_evidence(root: Path | None = None) -> dict:
    """从宿主入口源码取证「验证后强制回滚」开关（只读源码，带 SHA-256）。

    这是**文件证据**：入口源码里 ``rollback_after_verify=True`` 是硬编码的，
    且该入口是 07 唯一的真实写入口。找不到文件时返回 ``None``（不猜）。
    """
    import hashlib
    import re

    root = Path(root) if root else Path(__file__).resolve().parents[4]
    path = root / HOST_WRITE_ENTRY
    if not path.is_file():
        return {"rollbackAfterVerify": None, "source": HOST_WRITE_ENTRY,
                "evidence": "入口源码不存在，无法确认宿主回滚模式"}
    raw = path.read_bytes()
    text = raw.decode("utf-8", errors="replace")
    m = re.search(r"rollback_after_verify\s*=\s*(True|False)", text)
    if not m:
        return {"rollbackAfterVerify": None, "source": HOST_WRITE_ENTRY,
                "evidence": "入口源码未出现 rollback_after_verify 赋值，无法确认宿主回滚模式"}
    line_no = text[:m.start()].count("\n") + 1
    return {
        "rollbackAfterVerify": m.group(1) == "True",
        "source": f"{HOST_WRITE_ENTRY}:{line_no}",
        "evidence": {
            "file": HOST_WRITE_ENTRY,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "line": line_no,
            "text": m.group(0),
        },
    }


# ================================================================ 结论

def _fmt_erc(entry: dict | None) -> str:
    if not entry:
        return "未知"
    err = entry.get("errorCount")
    warn = entry.get("warningCount")
    gate = entry.get("gatePassed")
    parts = [f"{err} 错" if err is not None else "错误数未知",
             f"{warn} 警告" if warn is not None else "警告数未知",
             f"原始门禁 {'true' if gate else 'false'}" if gate is not None else "原始门禁未知"]
    return "、".join(parts)


def conclude(d: Derivation, model: dict | None = None) -> dict:
    """由推导出的事实生成中文结论句与事实清单。**不推断成功**。"""
    f = d.facts
    lines: list[str] = []
    executed = f.get("executed")
    status = f.get("status")
    added = f.get("addedComponents") or []

    # 0. 事务身份核对失败要先说：串错事务时后面每条事实都不属于该 ID
    if f.get("transactionIdConfirmed") is False:
        lines.append("串错事务：请求核对的事务 ID 与记录中的事务 ID 不一致，"
                     "以下事实不能作为该事务的结论，需按正确事务重新取证。")

    # 1. 写入
    if executed is True:
        n = f.get("appliedCount")
        target = "；".join(
            f"{c['designator']}（{c.get('componentName') or '型号未知'}，"
            f"{c.get('value') or '数值未知'}）" for c in added) if added else "（快照未列出新增器件）"
        lines.append(f"已写入 {n} 次，新增 {target}。")
    elif executed is False:
        lines.append("未写入：记录显示实际写入条数为 0，本次没有任何改动。")
    else:
        lines.append("是否写入无法确认：记录不足以判定实际写入次数。")

    # 2. 验证
    ver = f.get("verificationPassed")
    sem = f.get("semanticRepairVerified")
    if ver is True:
        lines.append("写入后验证通过"
                     + ("，语义修复核验通过。" if sem is True else
                        ("，但语义核验未通过。" if sem is False else "，语义核验结果未知。")))
    elif ver is False:
        lines.append("写入后验证未通过。")
    else:
        lines.append("写入后验证结果未知。")

    # 3. 恢复
    rec = f.get("recovery") or {}
    if f.get("recoveryConfirmed") is True:
        lines.append("已按要求撤销，回滚核验通过且与写入前逐字节一致，恢复一致。")
    elif f.get("recoveryConfirmed") is False:
        lines.append("恢复不一致：回滚核验未通过或存在差异，需人工介入。")
    elif rec:
        lines.append("恢复情况无法确认：回滚记录不完整或缺少三态比对。")
    elif executed is False:
        lines.append("无需恢复：本次没有写入。")
    else:
        lines.append("恢复情况无法确认：记录中没有回滚段。")

    # 4. 关闭
    if f.get("closeConfirmed") is True:
        lines.append("会话关闭已确认。")
    elif f.get("closeConfirmed") is False:
        lines.append("会话关闭**未确认**。")
    else:
        lines.append("会话关闭情况无法确认。")

    # 5. 补丁是否保留
    if executed is True and f.get("recoveryConfirmed") is True and status == ROLLED_BACK:
        lines.append("没有保留该补丁：事务终态为 ROLLED_BACK，新增图元已全部撤销。")
    elif executed is True and status == COMMITTED:
        lines.append("补丁已提交保留（终态 COMMITTED），与「验证后撤销」不同。")
    elif executed is True and status == MANUAL_REVIEW:
        lines.append("补丁是否保留无法确认：事务停在 MANUAL_REVIEW，需人工处理。")
    elif executed is False:
        lines.append("没有补丁可保留：本次未写入。")
    else:
        lines.append("补丁是否保留无法确认。")

    # 6. ERC 三个时点
    lines.append(f"写入前 ERC：{_fmt_erc(f.get('ercBefore'))}。")
    lines.append(f"写入后 ERC：{_fmt_erc(f.get('ercAfter'))}。")
    lines.append(f"撤销后 ERC：{_fmt_erc(f.get('ercAfterRollback'))}。")

    # 7. 只读标记
    if "readOnly" in f:
        lines.append("工程只读标记：" + ("未知（编辑器未返回布尔值）" if f.get("readOnly") is None
                                        else str(f.get("readOnly"))) + "。")

    # 8. 撤销原因（只在有依据时）
    reason = rollback_reason(d)
    lines.append(reason)

    # 9. 模型摘要与事实的冲突（在结论里显式呈现，不只藏在明细段）
    if model and model.get("summary") is not None:
        conflicts = model.get("conflicts") or []
        if conflicts:
            claims = "；".join(f"{c['claim']}，但{c['fact']}" for c in conflicts)
            lines.append(f"与事实冲突：模型摘要与结构化记录矛盾——{claims}。"
                         "原文保留供审计，事实以记录为准，摘要不改写用户结论。")
        else:
            lines.append("模型摘要与结构化记录未发现冲突。")

    return {
        "sentences": lines,
        "unconfirmed": d.unconfirmed,
        "conflicts": d.conflicts,
        "complete": not d.unconfirmed,
    }


def rollback_reason(d: Derivation) -> str:
    """只说明**记录里有依据**的撤销原因。"""
    f = d.facts
    if f.get("transactionIdConfirmed") is not True:
        return "事务归属无法确认，不能判断撤销原因。"
    if f.get("executed") is False:
        return "撤销原因：本次没有写入，不存在撤销。"
    perms = f.get("permissions") or {}
    status = f.get("status")
    if status == ROLLED_BACK:
        # patch.apply 的失败分支同样会回滚。宿主模式只解释成功路径。
        if f.get("verificationPassed") is False:
            return "写入后验证未通过，事务按失败处理流程回滚。"
        if f.get("verificationPassed") is not True or f.get("executed") is not True:
            return "事务记录为 ROLLED_BACK，缺少核实写入及验证结果的证据，撤销原因未知。"
        if perms.get("rollbackAfterVerify") is True:
            src = perms.get("rollbackAfterVerifySource") or "记录"
            ev = perms.get("rollbackAfterVerifyEvidence") or {}
            extra = (f"（依据：{src}，源码 SHA-256 {str(ev.get('sha256'))[:16]}…）"
                     if ev.get("sha256") else f"（依据：{src}）")
            return ("撤销原因：宿主以「验证后强制回滚」模式执行"
                    "（rollback_after_verify=True），验证通过后按该模式撤销，"
                    f"并非因验证失败{extra}。")
        if d.unconfirmed and any(u["field"] == "permissions" for u in d.unconfirmed):
            return ("撤销原因：记录未保存宿主回滚模式的依据，无法说明撤销是由谁、"
                    "按什么要求触发的（不得推断为验证失败）。")
        return ("撤销原因：记录只给出终态 ROLLED_BACK，未保存回滚触发依据，"
                "因此不能说明撤销原因。")
    if status == MANUAL_REVIEW:
        return "撤销原因：事务进入 MANUAL_REVIEW，撤销与恢复均未确认，需人工处理。"
    if status == COMMITTED:
        return "撤销原因：事务已提交（COMMITTED），没有撤销。"
    return "撤销原因：无法确认（记录缺少可核对的终态依据）。"


# ================================================================ 模型原文

def model_section(bundle: dict, d: Derivation) -> dict:
    """模型原文与事实的矛盾核对（保留原文供审计，不改写结论）。"""
    rec = bundle.get("records") or {}
    review = rec.get("review") or {}
    copy = rec.get("copyReport") or {}
    summary = None
    source = None
    # 新版 followup.summary 为程序生成，绝不能当作模型原话参与冲突核对。
    key = ("modelFollowup" if any("modelFollowup" in item or "operationReport" in item
                                  for item in (review, copy)) else "followup")
    for name, item in (("review.json", review), ("copy_report.json", copy)):
        raw = item.get(key)
        if isinstance(raw, dict) and isinstance(raw.get("summary"), str):
            if summary is None:
                summary = raw["summary"]
                source = f"{name}:{key}.summary"
            elif summary != raw["summary"]:
                d.conflict("modelFollowup", "两份记录中的模型原文不一致",
                           [source, f"{name}:{key}.summary"])
    claims = detect_claims(summary) if summary else {}
    conflicts: list[dict] = []
    f = d.facts
    if summary is not None:
        if claims.get("deniesWrite") and f.get("executed") is True:
            conflicts.append({
                "claim": "摘要称没有写入",
                "fact": f"记录显示已写入 {f.get('appliedCount')} 次",
                "verdict": "conflict",
            })
        if claims.get("claimsSuccess") and f.get("verificationPassed") is False:
            conflicts.append({"claim": "摘要称验证成功",
                              "fact": "验证记录 passed=false", "verdict": "conflict"})
        if claims.get("claimsSuccess") and f.get("recoveryConfirmed") is False:
            conflicts.append({"claim": "摘要称成功",
                              "fact": "恢复核验未通过", "verdict": "conflict"})
        if (claims.get("blamesGate") and f.get("recoveryConfirmed") is True
                and f.get("status") == ROLLED_BACK and f.get("verificationPassed") is True):
            perms = f.get("permissions") or {}
            if perms.get("rollbackAfterVerify") is True:
                conflicts.append({
                    "claim": "摘要把撤销归因于原始门禁 gatePassed=false",
                    "fact": ("验证通过后由宿主按「验证后强制回滚」模式撤销"
                             "（rollback_after_verify=True）"),
                    "verdict": "conflict",
                })
    return {"summary": summary, "summarySource": source, "claims": claims,
            "conflicts": conflicts,
            "policy": "模型摘要只作审计原文保留；事实以结构化记录为准，摘要不得覆盖用户结论"}


def detect_claims(summary: str) -> dict:
    """从模型摘要里识别**可核对的断言**（只做文本匹配，不改写原文）。"""
    import re

    text = str(summary or "").lower()
    # 只陈述原始 ERC 门禁未通过，不构成对回滚原因的指认。
    gate = r"(?:gate|门禁)[^。.!?；;\n]{0,22}(?:false|fail|未通过|失败)"
    cause = r"(?:because|due to|caused by|owing to|由于|因为|因)"
    blamed = re.search(rf"{cause}[^。.!?；;\n]{{0,50}}{gate}|"
                       rf"{gate}[^。.!?；;\n]{{0,18}}(?:caused|triggered|led to|导致|触发)", text)
    return {
        "deniesWrite": bool(re.search(
            r"\bno writes?\b(?!(?: were| was)? (?:retained|left|remain|persist))|"
            r"did not write|nothing was written|未写入|没有写入", text)),
        "claimsSuccess": bool(re.search(
            r"(?<!not )\b(?:successful(?:ly)?|succeeded)\b|(?<![未不])成功|已修复", text)),
        "blamesGate": bool(blamed and not re.search(
            r"not (?:because|due to|caused by)|并非因|不是因", text)),
    }


# ================================================================ 逐条发现

CATEGORY_LABELS = {
    "missing_pullup": "缺上拉",
    "bad_resistor": "上拉阻值不符",
    "missing_decoupling": "网络级缺去耦",
    "missing_input_capacitor": "输入滤波缺失",
    "insufficient_voltage_derating": "电容耐压不足",
    "insufficient_voltage_derating_unknown": "耐压缺规格证据（待查）",
    "insufficient_voltage_derating_conflict": "耐压结论与事实冲突（未确认）",
    "over_voltage_direct_drive": "跨压直连（已确认）",
    # 模型称跨压但两侧域/方向证据不足：只作未确认风险，**不得**呈现为确认跨压
    "over_voltage_risk_unconfirmed": "跨压风险（证据不足，未确认）",
    "insufficient_evidence": "证据不足（待查）",
}

#: 这些类别在证据齐备时属于**已确认**缺陷；跨压只有在两侧域与方向都成立时才算确认，
#: 因此 ``over_voltage_direct_drive`` 单列，由发现自带的 ``confirmed`` 决定。
CONFIRMED_CATEGORIES = {
    "missing_pullup", "bad_resistor", "missing_decoupling",
    "missing_input_capacitor", "insufficient_voltage_derating",
    "over_voltage_direct_drive",
}

NEXT_STEP = {
    "missing_pullup": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_decoupling": "可生成只读补丁预检；实写需宿主显式授权并验证后撤销",
    "missing_input_capacitor": "仅报告或转人工：本底座不自动加输入电容",
    "insufficient_voltage_derating": "转人工核对器件手册额定耐压后再换料，程序不从型号猜额定值",
    "insufficient_voltage_derating_unknown":
        "待查：补齐器件手册额定耐压证据后再判定；不得按型号或答案键补证",
    "insufficient_voltage_derating_conflict":
        "待查：复核模型耐压结论与已知额定值事实的冲突",
    "over_voltage_direct_drive": "仅报告或转人工：分压/电平转换不在本轮自动修复范围",
    "over_voltage_risk_unconfirmed":
        "待查：先补齐两侧供电域与驱动/接收方向证据；补齐前不得对外称为确认跨压",
    "insufficient_evidence": "待查：补齐该网的供电域或方向证据后再判定",
}


def _refusal_reason(refused) -> str:
    """``refused`` 可能是字符串、列表或字典；三种都要能读。

    实测缺陷（08_audit_R1/extra.log）：模型在参数阶段放弃时 ``refused`` 被写成
    字符串，早期实现对字符串调用 ``.get`` 直接抛
    ``AttributeError: 'str' object has no attribute 'get'``，整份报告渲染失败。
    """
    if isinstance(refused, str):
        return refused
    if isinstance(refused, dict):
        return str(refused.get("reason") or refused)
    if isinstance(refused, (list, tuple)):
        if not refused:
            return "预检拒绝（未给出原因）"
        first = refused[0]
        if isinstance(first, dict):
            return str(first.get("reason") or first)
        return str(first)
    return str(refused) if refused is not None else "预检拒绝（未给出原因）"


def _card_facts(card: dict) -> dict:
    """卡片事实摘要：07 与 08 两种卡片字段都要能读。"""
    pins = card.get("pins") or {}
    supply_v = card.get("supply_V") or {}
    return {
        "pinCount": card.get("pinCount") if card.get("pinCount") is not None else len(pins),
        "railVoltageV": card.get("railVoltageV"),
        "railVoltageSource": card.get("railVoltageSource") or
                             ("net-name" if card.get("railVoltageV") is not None else "missing"),
        "supplyVoltages": supply_v or None,
        "icRails": card.get("IC_rails") or None,
        "missingFields": card.get("missingFields"),
    }


def _values_from_facts(card: dict) -> list[dict]:
    """从模型实际收到的卡片里取可核查数值，并保留单位与来源。

    07 的卡片用 ``ref/uF/ohms`` 与 ``other``；08 的卡片用 ``nF/ohms`` 与 ``to``。
    两种都要能读，且都必须带单位与来源字段；来源缺失就写 ``missing``。
    """
    values: list[dict] = []
    for cap in card.get("capacitors") or []:
        if not isinstance(cap, dict):
            continue
        nf = cap.get("nF")
        uf = cap.get("uF")
        if nf is None and isinstance(uf, (int, float)):
            nf = float(uf) * 1000.0
        source = cap.get("nFSource") or ("component-value" if uf is not None
                                         else "missing")
        values.append({"ref": cap.get("ref") or cap.get("designator"),
                       "quantity": "capacitance",
                       "value": nf, "unit": "nF", "source": source,
                       "ratingV": cap.get("ratingV"),
                       "ratingSource": cap.get("ratingSource") or
                                       ("missing" if cap.get("ratingV") is None else "property"),
                       "otherNets": cap.get("to") or cap.get("other") or []})
    for res in card.get("resistors") or []:
        if not isinstance(res, dict):
            continue
        values.append({"ref": res.get("ref") or res.get("designator"),
                       "quantity": "resistance",
                       "value": res.get("ohms"), "unit": "Ω",
                       "source": res.get("ohmsSource") or
                                 ("component-value" if res.get("ohms") is not None else "missing"),
                       "otherNets": res.get("other") or res.get("to") or []})
    return values


def items_section(bundle: dict) -> list[dict]:
    """逐条关联网络、器件、脚号、证据、模型原文、数值单位、预检、拒绝原因、下一步。"""
    rec = bundle.get("records") or {}
    review = rec.get("review") or {}
    findings = review.get("findings") or []
    proposals = review.get("proposals") or []
    validation = review.get("validation") or []
    tools = {t.get("id"): t for t in (review.get("tools") or []) if isinstance(t, dict)}
    out: list[dict] = []
    for i, fnd in enumerate(findings):
        if not isinstance(fnd, dict):
            continue
        fid = fnd.get("id")
        trace = tools.get(fid) or {}
        proposal = next((p for p in proposals if p.get("findingId") == fid), None)
        preflight = next((v for v in validation
                          if (v.get("accepted") or [{}])[0].get("binding", {}).get("findingId") == fid
                          or (v.get("rejected") or [{}])[0].get("proposal", {}).get("findingId") == fid),
                         None)
        card = trace.get("facts") or {}
        values = _values_from_facts(card)
        rejection = None
        preflight_state = "not-requested"
        if proposal:
            if preflight and preflight.get("rejectedWholePlan"):
                preflight_state = "rejected"
                rejection = (preflight.get("rejected") or [{}])[0].get("reason")
            elif preflight and preflight.get("acceptedCount"):
                preflight_state = "passed-readonly"
            elif trace.get("refused"):
                preflight_state = "rejected"
                rejection = _refusal_reason(trace.get("refused"))
        cat = str(fnd.get("category") or "")
        # 是否「确认」：模型原始判断与证据等级分开呈现。
        # 未确认项（如证据不足的跨压）不得在报告里被读成已确认缺陷。
        confirmed = fnd.get("confirmed")
        if confirmed is None:
            confirmed = cat in CONFIRMED_CATEGORIES
        out.append({
            "index": i,
            "id": fid,
            "category": cat,
            "categoryLabel": CATEGORY_LABELS.get(cat, cat or "未分类"),
            "confirmed": bool(confirmed),
            "evidenceLevel": ("confirmed" if confirmed else "unconfirmed-risk"),
            "domainStatus": fnd.get("domainStatus"),
            "net": fnd.get("net"),
            "designator": fnd.get("designator"),
            "pin": fnd.get("pin"),
            "evidence": fnd.get("evidence"),
            "modelRaw": trace.get("submission"),
            "modelParameters": trace.get("parameters"),
            "facts": _card_facts(card),
            "values": values,
            "proposal": proposal,
            "preflight": preflight_state,
            "rejectionReason": rejection,
            "disposition": fnd.get("disposition"),
            "nextStep": NEXT_STEP.get(cat, "转人工复核"),
        })
    return out


# ================================================================ 汇总

def build(bundle: dict) -> dict:
    """生成唯一事实源（中文与 JSON 都从这里渲染）。"""
    d = derive(bundle)
    model = model_section(bundle, d)
    conclusion = conclude(d, model)
    items = items_section(bundle)
    rec = bundle.get("records") or {}
    files = bundle.get("files") or {}
    return {
        "schemaVersion": SCHEMA_VERSION,
        "source": {"folder": bundle.get("folder"), "files": files},
        "transactionId": d.facts.get("transactionId"),
        "transactionIdConfirmed": d.facts.get("transactionIdConfirmed"),
        "identity": d.facts.get("identity"),
        "identityConfirmed": d.facts.get("identityConfirmed"),
        "facts": d.facts,
        "factSources": d.sources,
        "conclusion": conclusion,
        "model": model,
        "items": items,
        "counts": {
            "items": len(items),
            "findings": len((rec.get("review") or {}).get("findings") or []),
            "proposals": len((rec.get("review") or {}).get("proposals") or []),
            "unconfirmedFields": len(d.unconfirmed),
            # 结构化冲突与模型摘要冲突**分开计数**（R1-1 要求）：
            # 早期实现只报结构化冲突，于是「有两处摘要冲突却显示冲突 0」。
            "structuredConflicts": len(d.conflicts),
            "modelSummaryConflicts": len(model.get("conflicts") or []),
            "conflicts": len(d.conflicts) + len(model.get("conflicts") or []),
        },
    }


# ================================================================ 中文渲染

def render_zh(report: dict) -> str:
    """把 :func:`build` 的结果渲染成可直接打开的中文报告（Markdown）。"""
    f = report.get("facts") or {}
    c = report.get("conclusion") or {}
    m = report.get("model") or {}
    lines: list[str] = []
    lines.append(f"# 可信操作报告（事务 {report.get('transactionId') or '未知'}）")
    lines.append("")
    lines.append("> 本报告的每一项事实都来自结构化事务记录；模型自然语言只作审计原文保留，"
                 "不参与结论。字段缺失一律标为未知，不推断成功。")
    lines.append("")
    lines.append("## 1　结论")
    lines.append("")
    for s in c.get("sentences") or []:
        lines.append(f"- {s}")
    lines.append("")
    ident = report.get("identity") or {}
    lines.append("## 2　身份与授权")
    lines.append("")
    lines.append(f"- 工程 UUID：{ident.get('projectId') or '未知'}")
    lines.append(f"- 图页：{ident.get('schematicName') or '未知'} / {ident.get('pageName') or '未知'}"
                 f"（{ident.get('pageUuid') or '页 UUID 未知'}）")
    lines.append(f"- 事务 ID 与请求一致：{_tri(report.get('transactionIdConfirmed'))}")
    lines.append(f"- 多处身份一致：{_tri(report.get('identityConfirmed'))}")
    perms = f.get("permissions") or {}
    if perms:
        lines.append(f"- 写入授权依据：一次性副本={_tri(perms.get('disposableCopy'))}、"
                     f"启动前独占={_tri(perms.get('exclusiveBeforeStart'))}、"
                     f"身份检查={_tri(perms.get('identityCheckOk'))}、"
                     f"注册工程排除={perms.get('registryExcluded') or '未知'} 个、"
                     f"验证后强制回滚={_tri(perms.get('rollbackAfterVerify'))}")
    else:
        lines.append("- 写入授权依据：未知")
    lines.append(f"- 工程只读标记：{'未知（编辑器未返回布尔值）' if f.get('readOnly') is None else f.get('readOnly')}")
    lines.append("")
    lines.append("## 3　操作与执行")
    lines.append("")
    ops = f.get("operations") or []
    if ops:
        lines.append("| # | 操作 | 锚点 | 目标网 | 对端 | 数值 |")
        lines.append("|---|---|---|---|---|---|")
        for i, op in enumerate(ops, 1):
            lines.append(f"| {i} | {op.get('op')} | {op.get('at')} | {op.get('net')} | "
                         f"{op.get('to')} | {op.get('value')} |")
    else:
        lines.append("- 操作清单：未知或为空")
    lines.append("")
    added = f.get("addedComponents") or []
    if added:
        lines.append("实际新增器件（来自写后快照与写前快照的差集）：")
        lines.append("")
        lines.append("| 位号 | 型号 | 封装 | 数值 | 引脚连接 |")
        lines.append("|---|---|---|---|---|")
        for a in added:
            pins = "、".join(f"{k}→{v}" for k, v in sorted((a.get("pins") or {}).items()))
            lines.append(f"| {a['designator']} | {a.get('componentName')} | "
                         f"{a.get('footprint')} | {a.get('value')} | {pins} |")
        lines.append("")
    lines.append(f"- 实际写入条数：{f.get('appliedCount') if f.get('appliedCount') is not None else '未知'}")
    lines.append(f"- 事务状态：{f.get('status') or '未知'}")
    lines.append("")
    lines.append("## 4　验证与恢复")
    lines.append("")
    lines.append("| 时点 | 错误数 | 警告数 | 原始门禁 |")
    lines.append("|---|---|---|---|")
    for key, label in (("ercBefore", "写入前"), ("ercAfter", "写入后"),
                       ("ercAfterRollback", "撤销后")):
        e = f.get(key) or {}
        lines.append(f"| {label} | {_val(e.get('errorCount'))} | {_val(e.get('warningCount'))} | "
                     f"{_val(e.get('gatePassed'))} |")
    lines.append("")
    rb = f.get("recovery") or {}
    if rb:
        lines.append(f"- 回滚：已尝试={_tri(rb.get('attempted'))}、已执行={_tri(rb.get('executed'))}、"
                     f"核验通过={_tri(rb.get('verified'))}、一致={_tri(rb.get('consistent'))}")
        lines.append(f"- 回滚差异：{rb.get('differences') if rb.get('differences') else '无'}")
        detail = rb.get("detail") or {}
        if detail:
            lines.append(f"- 撤销图元：器件 {detail.get('components', '未知')}、"
                         f"导线 {detail.get('wires', '未知')}、"
                         f"网络标记 {detail.get('netFlags', '未知')}、"
                         f"网络标签 {detail.get('netLabels', '未知')}")
    else:
        lines.append("- 回滚记录：未知")
    close = f.get("close") or {}
    lines.append(f"- 会话关闭：{('已确认（' + str(close.get('confirmedStatus')) + '）') if f.get('closeConfirmed') else '未确认或未知'}")
    lines.append("")
    lines.append("## 5　模型原文与冲突")
    lines.append("")
    if m.get("summary") is None:
        lines.append("- 模型摘要：记录中没有模型摘要")
    else:
        lines.append(f"- 模型摘要原文（{m.get('summarySource')}）：「{m['summary']}」")
        conflicts = m.get("conflicts") or []
        if conflicts:
            lines.append("- **与事实冲突**：")
            for cf in conflicts:
                lines.append(f"  - 摘要称：{cf['claim']}；事实：{cf['fact']}")
            lines.append("- 处理：原文保留供审计，事实以结构化记录为准，摘要不改写用户结论。")
        else:
            lines.append("- 与结构化事实未发现冲突")
    lines.append("")
    lines.append("## 6　逐条发现")
    lines.append("")
    items = report.get("items") or []
    if not items:
        lines.append("- 本事务记录没有关联的模型发现")
    for it in items:
        lines.append(f"### {it['id'] or '未编号'}　{it['categoryLabel']}")
        lines.append("")
        lines.append(f"- 证据等级：{'已确认' if it.get('confirmed') else '未确认（仅风险，不得读作确认缺陷）'}"
                     + (f"；域证据状态 {it['domainStatus']}" if it.get("domainStatus") else ""))
        lines.append(f"- 网络：{it.get('net') or '未知'}　器件：{it.get('designator') or '未知'}　"
                     f"脚号：{it.get('pin') or '未知'}")
        lines.append(f"- 证据引用：{it.get('evidence') or '未知'}")
        lines.append(f"- 模型原文：{it.get('modelRaw') or '（无）'}")
        if it.get("modelParameters"):
            lines.append(f"- 模型参数：{it['modelParameters']}")
        vals = it.get("values") or []
        if vals:
            for v in vals:
                unit = v.get("unit")
                lines.append(f"- 可核查数值：{v['ref']} {v['quantity']}={_val(v.get('value'))}{unit or ''}"
                             f"（来源 {v.get('source')}）"
                             + (f"，耐压 {v.get('ratingV')}V（来源 {v.get('ratingSource')}）"
                                if v.get("ratingV") is not None else "，耐压未知"))
        else:
            lines.append("- 可核查数值：该网络上没有电阻/电容等可核查数值元件"
                         "（这本身是本条发现的事实依据之一）")
        facts = it.get("facts") or {}
        if facts.get("missingFields"):
            lines.append(f"- 缺失字段：{'、'.join(facts['missingFields'])}")
        lines.append(f"- 预检：{it.get('preflight')}")
        if it.get("rejectionReason"):
            lines.append(f"- 拒绝原因：{it['rejectionReason']}")
        if it.get("disposition"):
            lines.append(f"- 处置：{it['disposition']}")
        lines.append(f"- 下一步：{it.get('nextStep')}")
        lines.append("")
    lines.append("## 7　无法确认的字段")
    lines.append("")
    unc = c.get("unconfirmed") or []
    if not unc:
        lines.append("- 无：本记录的所有必核字段均有依据")
    else:
        lines.append("| 字段 | 说明 | 来源 |")
        lines.append("|---|---|---|")
        for u in unc:
            lines.append(f"| {u['label']} | {u['why']} | {'、'.join(u['sources']) or '—'} |")
    lines.append("")
    lines.append("## 8　统计")
    lines.append("")
    counts = report.get("counts") or {}
    lines.append(f"- 逐条发现 {counts.get('items', 0)} 条；"
                 f"无法确认字段 {counts.get('unconfirmedFields', 0)} 个；"
                 f"结构化冲突 {counts.get('structuredConflicts', 0)} 处；"
                 f"模型摘要冲突 {counts.get('modelSummaryConflicts', 0)} 处")
    return "\n".join(lines) + "\n"


def _val(v: Any) -> str:
    if v is None:
        return "未知"
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _tri(v: Any) -> str:
    if v is None:
        return "未知"
    return "是" if v else "否"


# ================================================================ 落盘

def write_report(bundle: dict, out_dir: Path, *, stem: str = "report") -> dict:
    """把报告写成 ``<stem>.json`` 与 ``<stem>.md``（同源）。只写报告，不写工程。"""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    report = build(bundle)
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_zh(report), encoding="utf-8")
    return {"report": report, "json": str(json_path), "markdown": str(md_path)}
