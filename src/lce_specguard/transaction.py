# -*- coding: utf-8 -*-
"""事务状态机与持久化事务记录（任务书 03 §3.2/§4.7）。

状态机:
    CREATED → PREFLIGHT → SNAPSHOTTED → APPLYING → VERIFYING → VERIFIED
                                                            ├─ COMMITTED
                                                            └─ ROLLING_BACK → ROLLED_BACK | MANUAL_REVIEW
    PREFLIGHT 失败（零写入）→ REJECTED

- 每次调用一个 transactionId；非法状态转换抛 TransactionStateError。
- 关键状态转换与前后快照落盘到 logs/transactions/<transaction_id>/。
- MANUAL_REVIEW / 未终结事务会隔离其工程：同工程后续自动写入被阻止，
  直至调用 resolve_isolation() 记录解除依据（只读诊断不受影响）。
- 进程死亡时事务停留在非终结状态，下一次 apply 会识别并阻止继续写入（T19）。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class TransactionStateError(RuntimeError):
    pass


STATES = ("CREATED", "PREFLIGHT", "SNAPSHOTTED", "APPLYING", "VERIFYING", "VERIFIED",
          "COMMITTED", "ROLLING_BACK", "ROLLED_BACK", "REJECTED", "MANUAL_REVIEW")

TERMINAL_OK = {"COMMITTED", "ROLLED_BACK", "REJECTED"}
# MANUAL_REVIEW 也隔离，直到 isolationResolved 被记录才解除

TRANSITIONS = {
    "CREATED": {"PREFLIGHT", "REJECTED", "MANUAL_REVIEW"},
    "PREFLIGHT": {"SNAPSHOTTED", "REJECTED"},
    "SNAPSHOTTED": {"APPLYING", "REJECTED"},
    "APPLYING": {"VERIFYING", "ROLLING_BACK", "MANUAL_REVIEW", "REJECTED"},
    "VERIFYING": {"VERIFIED", "ROLLING_BACK", "MANUAL_REVIEW"},
    "VERIFIED": {"COMMITTED", "ROLLING_BACK"},
    "ROLLING_BACK": {"ROLLED_BACK", "MANUAL_REVIEW"},
    "COMMITTED": set(), "ROLLED_BACK": set(), "REJECTED": set(), "MANUAL_REVIEW": set(),
}


def default_store_root() -> Path:
    return Path(__file__).resolve().parents[2] / "logs" / "transactions"


def project_key(identity: dict) -> str:
    """工程级隔离键（任务书03A §3）：稳定工程 UUID 为准，页名/图名只作目标核对不入键。

    UUID 缺失时回退到全身份哈希（兼容无身份的旧记录）。"""
    import hashlib
    pid = str((identity or {}).get("projectId") or "")
    if pid:
        return hashlib.sha256(("uuid:" + pid).encode("utf-8")).hexdigest()[:16]
    raw = "|".join(str(identity.get(k, "")) for k in ("projectId", "schematicName", "pageName"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _same_project(a: dict, b: dict) -> bool:
    pa, pb = str((a or {}).get("projectId") or ""), str((b or {}).get("projectId") or "")
    if pa and pb:
        return pa == pb
    return project_key(a) == project_key(b)


class TransactionRecord:
    def __init__(self, identity: dict, operations: list, store_root: Path):
        self.transaction_id = str(uuid.uuid4())
        self.identity = dict(identity or {})
        self.project_key = project_key(self.identity)
        self.store_root = Path(store_root)
        self.dir = self.store_root / self.transaction_id
        self.status = "CREATED"
        self.created_at = _now()
        self.updated_at = self.created_at
        self.operations = operations
        self.errors: list[dict] = []          # {stage, error, at}
        self.verification: dict = {}
        self.rollback: dict = {}
        self.execution: dict = {}
        self.pcb: dict = {"requested": False, "imported": False}
        self.manual_review_required = False
        self.isolation_resolved: dict | None = None
        self.fingerprint_before: str | None = None
        self.fingerprint_after: str | None = None
        self.fingerprint_rollback: str | None = None
        self.notes: list[str] = []

    # -- 状态流转 --
    def transition(self, target: str) -> None:
        if target not in TRANSITIONS.get(self.status, set()):
            raise TransactionStateError(f"非法状态转换 {self.status} -> {target}（事务 {self.transaction_id}）")
        self.status = target
        self.updated_at = _now()
        if target == "MANUAL_REVIEW":
            self.manual_review_required = True
        self.persist()

    def add_error(self, stage: str, error: Any) -> None:
        self.errors.append({"stage": stage, "error": str(error), "at": _now()})
        self.updated_at = _now()
        self.persist()

    # -- 持久化 --
    def _write_json(self, name: str, payload: Any) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.dir / (name + ".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.dir / name)

    def persist(self) -> None:
        self._write_json("transaction.json", self.as_dict())
        self._write_json("operations.json", self.operations)

    def save_baseline(self, baseline: dict) -> None:
        self.fingerprint_before = baseline.get("fingerprint")
        self._write_json("snapshot_before.json", baseline)
        self.persist()

    def save_after(self, baseline: dict, suffix: str = "after") -> None:
        if suffix == "after":
            self.fingerprint_after = baseline.get("fingerprint")
        elif suffix == "rollback":
            self.fingerprint_rollback = baseline.get("fingerprint")
        name = "snapshot_after.json" if suffix == "after" else "snapshot_rollback.json"
        self._write_json(name, baseline)
        self.persist()

    def save_verification(self, payload: dict) -> None:
        self.verification = payload
        self._write_json("verification.json", payload)
        self.persist()

    def save_rollback(self, payload: dict) -> None:
        self.rollback = payload
        self._write_json("rollback.json", payload)
        self.persist()

    def save_diff(self, payload: dict) -> None:
        self._write_json("diff.json", payload)

    def as_dict(self) -> dict:
        return {
            "transactionId": self.transaction_id,
            "status": self.status,
            "projectKey": self.project_key,
            "identity": self.identity,
            "createdAt": self.created_at, "updatedAt": self.updated_at,
            "execution": self.execution, "verification": self.verification,
            "pcb": self.pcb, "rollback": self.rollback,
            "manualReviewRequired": self.manual_review_required,
            "isolationResolved": self.isolation_resolved,
            "errors": self.errors,
            "fingerprints": {"before": self.fingerprint_before, "after": self.fingerprint_after,
                             "rollback": self.fingerprint_rollback},
            "notes": self.notes,
        }

    def result_dict(self) -> dict:
        return {
            "transactionId": self.transaction_id,
            "status": self.status,
            "execution": self.execution,
            "verification": self.verification,
            "pcb": self.pcb,
            "rollback": self.rollback,
            "manualReviewRequired": self.manual_review_required,
            "errors": self.errors,
            "transactionDir": str(self.dir),
        }


def list_transactions(store_root: Path) -> list[dict]:
    root = Path(store_root)
    out = []
    if not root.exists():
        return out
    for d in sorted(root.iterdir()):
        f = d / "transaction.json"
        if f.is_file():
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except Exception:  # noqa: BLE001
                continue
    return out


def blocking_transactions(store_root: Path, identity: dict) -> list[dict]:
    """同工程（UUID 级）未解除隔离的事务（MANUAL_REVIEW 未解除，或非终结的疑似中断事务）。

    匹配双轨：新记录有 projectId 时按 UUID；旧记录 projectKey 为页级键时按身份兜底匹配，
    故换页不能绕过既有隔离。"""
    out = []
    for tx in list_transactions(store_root):
        if not _same_project(tx.get("identity") or {}, identity or {}):
            continue
        if tx.get("isolationResolved"):
            continue
        st = tx.get("status")
        sync_unknown = bool((tx.get("pcbSync") or {}).get("syncUnknown"))
        if sync_unknown or st == "MANUAL_REVIEW" or (st not in TERMINAL_OK and st != "MANUAL_REVIEW"):
            out.append(tx)
    return out


def resolve_isolation(store_root: Path, transaction_id: str, reason: str, resolved_by: str = "operator") -> dict:
    """有记录地解除某 MANUAL_REVIEW 事务对工程的隔离（不删除任何记录）。"""
    d = Path(store_root) / transaction_id
    f = d / "transaction.json"
    if not f.is_file():
        raise TransactionStateError(f"事务不存在: {transaction_id}")
    tx = json.loads(f.read_text(encoding="utf-8"))
    tx["isolationResolved"] = {"reason": reason, "by": resolved_by, "at": _now()}
    tx["updatedAt"] = _now()
    tmp = d / "transaction.json.tmp"
    tmp.write_text(json.dumps(tx, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(f)
    return tx


def create_isolation_record(store_root, identity: dict, reason: str, source_transaction_id: str | None = None) -> dict:
    """为已提交事务之后发生的独立失败（如显式 PCB 同步失败）建立隔离记录。

    不改动来源事务终态；新记录本身即 MANUAL_REVIEW，阻止同工程后续自动写入。
    """
    tx = TransactionRecord(identity, [], Path(store_root))
    tx.persist()
    tx.add_error("isolation", reason)
    tx.notes.append(f"sourceTransaction={source_transaction_id}")
    tx.transition("MANUAL_REVIEW")
    tx.persist()
    return tx.as_dict()


def get_transaction(store_root, transaction_id: str) -> dict | None:
    f = Path(store_root) / str(transaction_id) / "transaction.json"
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def validate_pcb_ticket(store_root, ticket_id: str | None, identity: dict,
                        current_fingerprint: str | None) -> tuple[dict | None, str]:
    """显式 PCB 同步票据校验（任务书03A §2）。任一条件不满足即拒绝，返回原因。

    条件：票据存在且已提交（COMMITTED，非回滚/失败/手动）∧ ERC/网表/预期变化全项复验通过
    ∧ 未标记人工检查 ∧ 工程 UUID、原理图、页面、PCB 身份与当前目标一致 ∧ 未被隔离
    ∧ 未曾同步/结果未知 ∧ 当前指纹与票据提交后指纹一致（防过期）。
    """
    if not ticket_id:
        return None, "缺少票据（verified_by_transaction）"
    tx = get_transaction(store_root, ticket_id)
    if tx is None:
        return None, f"票据事务不存在或记录损坏: {ticket_id}"
    stored = tx.get("identity") or {}
    if not stored.get("projectId"):
        return None, "票据缺少工程 UUID 身份"
    if str(stored.get("projectId")) != str((identity or {}).get("projectId") or ""):
        return None, "跨工程票据：事务工程 UUID 与当前工程不一致"
    for field in ("schematicName", "pageName", "pageUuid", "pcbUuid"):
        cur = str((identity or {}).get(field) or "")
        old = str(stored.get(field) or "")
        if not old:
            return None, f"票据缺少身份字段 {field}"
        if not cur:
            return None, f"当前身份缺少 {field}，拒绝放行"
        if cur != old:
            return None, f"身份不一致：{field} 票据={old} 当前={cur}"
    if tx.get("status") != "COMMITTED":
        return None, f"票据事务状态为 {tx.get('status')}，仅 COMMITTED 可放行同步"
    if tx.get("manualReviewRequired"):
        return None, "票据事务已标记需人工检查"
    ver = tx.get("verification") or {}
    for key in ("preflightPassed", "ercPassed", "netlistReadPassed"):
        if ver.get(key) is not True:
            return None, f"复验证据不完整：{key}={ver.get(key)!r}"
    if ver.get("expectedChangesPassed") is not True:
        return None, f"复验证据不完整：expectedChangesPassed={ver.get('expectedChangesPassed')!r}"
    sync = tx.get("pcbSync") or {}
    if sync.get("imported"):
        return None, "该票据已完成同步，拒绝重复导入"
    if sync.get("failed"):
        return None, "该票据同步已明确失败，禁止复用（需新的已提交原理图事务）"
    if sync.get("syncUnknown"):
        return None, "该票据上次同步结果未知，拒绝再次导入（工程已隔离待人工确认）"
    blockers = [b for b in blocking_transactions(Path(store_root), stored)
                if b.get("transactionId") != ticket_id]
    if blockers:
        return None, f"工程存在未解除隔离事务 {[b.get('transactionId') for b in blockers]}，拒绝同步"
    fp_after = (tx.get("fingerprints") or {}).get("after")
    if not fp_after:
        return None, "票据缺少提交后指纹证据"
    if not current_fingerprint:
        return None, "当前工程指纹不可用，拒绝放行"
    if current_fingerprint != fp_after:
        return None, "票据已过期：当前工程指纹与提交时不一致"
    return tx, ""


def mark_pcb_sync(store_root, ticket_id: str, *, imported: bool, fingerprint: str | None,
                  error: str | None = None, sync_unknown: bool = False,
                  failed: bool = False, response=None, extra: dict | None = None) -> dict | None:
    tx = get_transaction(store_root, ticket_id)
    if tx is None:
        return None
    tx["pcbSync"] = {"imported": bool(imported), "syncUnknown": bool(sync_unknown),
                     "failed": bool(failed), "response": response,
                     "fingerprint": fingerprint, "error": error, "at": _now()}
    if extra:
        tx["pcbSync"].update(extra)
    tx["updatedAt"] = _now()
    d = Path(store_root) / str(ticket_id)
    tmp = d / "transaction.json.tmp"
    tmp.write_text(json.dumps(tx, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(d / "transaction.json")
    return tx


def update_ticket_fields(store_root, ticket_id: str, fields: dict) -> dict | None:
    tx = get_transaction(store_root, ticket_id)
    if tx is None:
        return None
    tx.update(fields or {})
    tx["updatedAt"] = _now()
    d = Path(store_root) / str(ticket_id)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "transaction.json.tmp"
    tmp.write_text(json.dumps(tx, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    tmp.replace(d / "transaction.json")
    return tx


def ticket_dir(store_root, ticket_id: str) -> Path:
    return Path(store_root) / str(ticket_id)
