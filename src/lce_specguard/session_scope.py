# -*- coding: utf-8 -*-
"""会话所有权作用域（任务书 06 §2）。

为什么需要这个模块
    旧 ``scripts/benchmark_models.py`` 里有 ``_close_all_sessions()``：它遍历
    ``session list`` 把**所有**未关闭会话一律 ``close``。这会把用户手工打开的
    窗口、其它任务正在用的会话、以及正式设计所在的编辑器一起关掉。任务书 06
    明确禁止这种全局清会话逻辑。

本模块的边界
    1. 只登记并关闭**本进程自己创建**的会话；
    2. 关闭前逐项核对 ``sessionId`` + 工程 UUID + 原理图/图页身份，任一不符即
       放弃关闭并留证（``refused``），绝不对身份不明的会话动手；
    3. 所有事件写入 JSON 台账（created / closed / skipped / refused / adopted），
       供验收方复核；
    4. ``audit_sessions()`` 只读盘点，用于运行前确认没有会话冲突——只读，不关闭
       任何东西。

术语
    - owned：由本进程 ``open_owned()`` 创建并登记过的会话；
    - foreign：本进程没有登记过的会话（用户的、别的任务的、编辑器自己开的）。
      本模块对 foreign 会话**只盘点、绝不关闭**。
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

#: 台账默认位置：包外 logs/，与事务证据同级，便于验收方统一查阅
def default_ledger_path() -> Path:
    root = Path(__file__).resolve().parents[2]
    return root / "logs" / "sessions" / "session_scope.json"


@dataclass
class OwnedSession:
    """本进程创建并登记的会话。"""

    session_id: str
    project_path: str
    project_id: str = ""
    schematic_name: str = ""
    page_name: str = ""
    created_at: float = field(default_factory=time.time)
    purpose: str = ""
    closed: bool = False

    def as_dict(self) -> dict:
        return {
            "sessionId": self.session_id,
            "projectPath": self.project_path,
            "projectId": self.project_id,
            "schematicName": self.schematic_name,
            "pageName": self.page_name,
            "createdAt": self.created_at,
            "purpose": self.purpose,
            "closed": self.closed,
        }


class SessionScope:
    """会话所有权台账 + 受控关闭。

    用法::

        scope = SessionScope(ledger_path)
        audit = scope.audit_sessions(cli)        # 只读盘点，确认无冲突
        sess = scope.open_owned(cli, path, purpose="case2 write")
        tk = AgentToolkit(sess, cli); tk.boot()
        scope.bind_identity(sess, tk)            # 登记工程/图页身份
        ...
        scope.close_owned(cli, sess)             # 只关自己这一个
    """

    def __init__(self, ledger_path: Path | str | None = None) -> None:
        self.ledger_path = Path(ledger_path) if ledger_path else default_ledger_path()
        self.owned: dict[str, OwnedSession] = {}
        self.events: list[dict] = []
        self._pid = os.getpid()
        self._started = time.time()

    # ------------------------------------------------------------ 台账
    def _event(self, kind: str, **fields: Any) -> None:
        self.events.append({"at": time.time(), "kind": kind, "pid": self._pid, **fields})

    def persist(self) -> Path:
        """把台账落盘（失败不抛，避免影响主流程）。"""
        payload = {
            "schemaVersion": 1,
            "pid": self._pid,
            "startedAt": self._started,
            "savedAt": time.time(),
            "owned": [s.as_dict() for s in self.owned.values()],
            "events": self.events,
        }
        try:
            self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.ledger_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.ledger_path)
        except Exception as exc:  # noqa: BLE001 - 台账失败不能拖垮主流程
            self._event("ledger_write_failed", error=f"{type(exc).__name__}: {exc}")
        return self.ledger_path

    # ------------------------------------------------------------ 只读盘点
    def audit_sessions(self, cli: Any) -> dict:
        """只读盘点编辑器会话。**不关闭任何会话。**

        返回 ``{active, foreign, total, conflicts}``。``conflicts`` 列出处于非
        closed 状态且不是本进程登记的会话——出现即应停止写入并保留证据。
        """
        try:
            sessions = cli.list_sessions() or []
        except Exception as exc:  # noqa: BLE001
            self._event("audit_failed", error=f"{type(exc).__name__}: {exc}")
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                    "active": [], "foreign": [], "total": 0, "conflicts": []}

        active: list[dict] = []
        foreign: list[dict] = []
        for s in sessions:
            sid = s.get("sessionId")
            status = str(s.get("status") or "")
            if status == "closed":
                continue
            view = {"sessionId": sid, "status": status, "headless": s.get("headless"),
                    "origin": s.get("origin"), "path": s.get("path"), "title": s.get("title")}
            active.append(view)
            if sid not in self.owned:
                foreign.append(view)

        self._event("audit", total=len(sessions), active=len(active), foreign=len(foreign))
        self.persist()
        return {"ok": True, "total": len(sessions), "active": active,
                "foreign": foreign, "conflicts": foreign}

    # ------------------------------------------------------------ 打开
    def open_owned(self, cli: Any, project_path: Path | str, *, purpose: str = "",
                   headless: bool = True) -> Any:
        """打开工程并登记为**本进程所有**。"""
        path = Path(project_path)
        sess = cli.open(path, headless=headless)
        rec = OwnedSession(session_id=sess.session_id,
                           project_path=str(getattr(sess, "project_path", path)),
                           purpose=purpose)
        self.owned[sess.session_id] = rec
        self._event("opened", sessionId=sess.session_id, path=rec.project_path,
                    purpose=purpose, headless=headless)
        self.persist()
        return sess

    def open_blank_owned(self, cli: Any, *, purpose: str = "",
                         headless: bool = True) -> Any:
        """打开**空白**无头会话并登记为本进程所有。

        任务书 06 整改 P0：只允许用新建空白会话，不得打开已有工程。
        """
        sess = cli.open_blank(headless=headless)
        rec = OwnedSession(session_id=sess.session_id,
                           project_path=getattr(sess, "project_path", "") or "",
                           purpose=purpose)
        self.owned[sess.session_id] = rec
        self._event("opened_blank", sessionId=sess.session_id,
                    purpose=purpose, headless=headless)
        self.persist()
        return sess

    def bind_identity(self, sess: Any, toolkit: Any) -> dict:
        """登记会话的工程/图页身份，供关闭前核对。"""
        sid = getattr(sess, "session_id", str(sess))
        rec = self.owned.get(sid)
        if rec is None:
            # 未登记的会话不纳入所有权：不登记、不关闭
            self._event("bind_refused_unowned", sessionId=sid)
            self.persist()
            return {"bound": False, "reason": "会话不是本进程创建，拒绝纳入所有权"}
        rec.project_id = str(getattr(toolkit, "project_id", "") or "")
        rec.schematic_name = str(getattr(toolkit, "schematic_name", "") or "")
        rec.page_name = str(getattr(toolkit, "page_name", "") or "")
        self._event("bound", sessionId=sid, projectId=rec.project_id,
                    schematicName=rec.schematic_name, pageName=rec.page_name)
        self.persist()
        return {"bound": True, "projectId": rec.project_id,
                "schematicName": rec.schematic_name, "pageName": rec.page_name}

    # ------------------------------------------------------------ 关闭
    def close_owned(self, cli: Any, sess: Any, *, verify_identity: dict | None = None,
                    destroy: bool = True) -> dict:
        """关闭**一个**本进程创建的会话。

        三道闸门（任一不过即拒绝关闭，留证但不抛）：
            1. 该 sessionId 必须在本进程台账里；
            2. 若给了 ``verify_identity``（projectId/schematicName/pageName），
               必须与登记身份一致；
            3. 关闭后回查 ``session list``，确认目标确实变为 closed。
        """
        sid = getattr(sess, "session_id", str(sess))
        rec = self.owned.get(sid)
        if rec is None:
            self._event("close_refused_unowned", sessionId=sid)
            self.persist()
            return {"ok": False, "refused": True, "sessionId": sid,
                    "reason": "会话不在本进程所有权台账内，拒绝关闭（可能是用户或其它任务的会话）"}

        if verify_identity:
            mismatches = []
            for key, attr in (("projectId", "project_id"),
                              ("schematicName", "schematic_name"),
                              ("pageName", "page_name")):
                want = verify_identity.get(key)
                have = getattr(rec, attr, "")
                if want and have and str(want) != str(have):
                    mismatches.append(f"{key}: 期望 {want} 实际 {have}")
            if mismatches:
                self._event("close_refused_identity", sessionId=sid, mismatches=mismatches)
                self.persist()
                return {"ok": False, "refused": True, "sessionId": sid,
                        "reason": "身份核对不一致，拒绝关闭", "mismatches": mismatches}

        try:
            result = cli.close(sid) if not destroy else self._close_with_destroy(cli, sid)
        except Exception as exc:  # noqa: BLE001
            self._event("close_failed", sessionId=sid, error=f"{type(exc).__name__}: {exc}")
            self.persist()
            return {"ok": False, "sessionId": sid, "error": f"{type(exc).__name__}: {exc}"}

        rec.closed = True
        # 回查确认
        confirmed = None
        try:
            for s in cli.list_sessions() or []:
                if s.get("sessionId") == sid:
                    confirmed = str(s.get("status") or "")
                    break
        except Exception:  # noqa: BLE001
            confirmed = None
        self._event("closed", sessionId=sid, confirmedStatus=confirmed,
                    cliResult=_short(result))
        self.persist()
        return {"ok": True, "sessionId": sid, "confirmedStatus": confirmed,
                "closedConfirmed": confirmed == "closed"}

    @staticmethod
    def _close_with_destroy(cli: Any, sid: str) -> Any:
        """带 --destroy 的关闭：直接发 CLI 子命令，避免依赖封装签名。"""
        env = cli.run(["session", "close", "--session", sid, "--destroy"], timeout=120)
        return env

    def close_all_owned(self, cli: Any) -> dict:
        """关闭本进程登记且尚未关闭的全部会话（仅限自己的）。"""
        results = []
        for rec in list(self.owned.values()):
            if rec.closed:
                continue
            results.append(self.close_owned(cli, rec.session_id))
        return {"closed": sum(1 for r in results if r.get("ok")),
                "refused": sum(1 for r in results if r.get("refused")),
                "results": results}

    # ------------------------------------------------------------ 汇总
    def summary(self) -> dict:
        return {
            "pid": self._pid,
            "ownedCount": len(self.owned),
            "closedCount": sum(1 for s in self.owned.values() if s.closed),
            "owned": [s.as_dict() for s in self.owned.values()],
            "eventCount": len(self.events),
            "ledgerPath": str(self.ledger_path),
        }


def _short(obj: Any, limit: int = 300) -> Any:
    try:
        text = json.dumps(obj, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        text = str(obj)
    return text if len(text) <= limit else text[:limit] + "…"
