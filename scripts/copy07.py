"""Single exclusive disposable EDA host. No existing-project argument or fixed-plan mode."""
import argparse
import json
import time
from pathlib import Path
import secrets

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"tests/cases"))
from batch07 import ROOT, configuration, engine, sha
from agent_review import _inject_single_defect, _registry_status
from builder import CaseBuilder
from lce_specguard import LcedaCli, SessionScope
from lce_specguard.agent_loop import LiveSource, verify_live_identity
from lce_specguard.transaction import blocking_transactions


def require(condition, why):
    if not condition:
        raise RuntimeError(why)


class StrictCli(LcedaCli):
    def list_sessions(self):
        response = self.run(["session", "list"])
        rows = response.get("value")
        require(response.get("ok") is True and isinstance(rows, list), "session list unavailable")
        require(all(r.get("sessionId") and r.get("status") for r in rows), "unknown session")
        require(len({r["sessionId"] for r in rows}) == len(rows), "duplicate session")
        return rows


def exclusions(pid, store):
    reg = _registry_status()
    require(reg["ok"] and reg["cases"], "registry unavailable")
    digest = sha(Path(reg["path"]))
    baseline = json.loads((ROOT/"baseline_06.json").read_text(encoding="utf8"))
    require(digest == baseline["files"]["tests/cases/projects_registry.json"], "registry drift")
    require(all(c.get("projectUuid") and c["projectUuid"] != pid
                for c in reg["cases"].values()), "excluded or unidentified project")
    for path in store.iterdir() if store.exists() else []:
        if path.is_dir():
            record = json.loads((path/"transaction.json").read_text(encoding="utf8"))
            require(record.get("identity", {}).get("projectId") and record.get("status"),
                    "unknown transaction")
    blockers = blocking_transactions(store, {"projectId": pid})
    require(not blockers, "unfinished transaction")
    return dict(registrySHA=digest, excluded=len(reg["cases"]), blockers=blockers,
                readOnlyExcluded=[n for n, c in reg["cases"].items() if c.get("readOnly")])


def current(cli, sid):
    return cli.invoke(sid, "review07_identity", """
const p = await eda.dmt_Project.getCurrentProjectInfo();
return {uuid:p?.uuid, name:p?.name, readOnly:p?.readOnly ?? p?.isReadOnly ?? null};
""", timeout_ms=60000)


def check_live(scope, cli, sid, pid, store, record):
    a = scope.audit_sessions(cli)
    event = dict(time=time.time(), session=a, pid=pid)
    record.append(event)
    require(a["ok"] and not a["foreign"] and len(a["active"]) == 1, "session conflict")
    row = a["active"][0]
    require(row["sessionId"] == sid and row.get("headless") is True and sid in scope.owned,
            "unknown session ownership/headless state")
    if pid:
        event["exclusions"] = exclusions(pid, store)
        p = event["current"] = current(cli, sid)
        require(p.get("uuid") == pid and p.get("readOnly") in (False, None), "changed/read-only")
    return a


def run(out, freeze):
    out.mkdir(parents=True)
    traces = out/"traces"
    traces.mkdir()
    client = engine.Local(traces)
    scope = SessionScope(ledger_path=out/"session_scope.json")
    cli = StrictCli(tmp=ROOT/"tmp"/out.name)
    sess = None
    pid = None
    ident = None
    audits = []
    report = dict(start=time.time(), stages=audits, config=freeze, successful=False)
    store = ROOT.parent/"logs/transactions"
    try:
        before = report["before"] = scope.audit_sessions(cli)
        require(before["ok"] and not before["active"], "not exclusive")
        sess = scope.open_blank_owned(cli, purpose="07 disposable", headless=True)
        sid = sess.session_id
        require(sid and sess.headless is True and not sess.project_path, "not blank headless")
        check_live(scope, cli, sid, None, store, audits)
        builder = CaseBuilder(cli, sid)
        name = "tx07_" + secrets.token_hex(10)
        pid = builder.create_project(name, name)
        require(pid and builder.project_uuid == pid, "invalid creation result")
        check_live(scope, cli, sid, pid, store, audits)
        board = report["board"] = builder.create_board()
        sch = board["schematic"]
        require(board["partCount"] == 0 and len(board["allBoards"]) == len(sch["pages"]) == 1,
                "not single blank page")
        tk = builder.attach()
        bound = report["bound"] = scope.bind_identity(sess, tk)
        require(bound["bound"] and bound["projectId"] == pid and tk._tx_store() == store, "binding")
        page = sch["pages"][0]
        ident = report["identity"] = dict(sessionId=sid, projectId=pid, pageUuid=page["uuid"],
                                        schematicName=sch["name"], pageName=page["name"])
        def audit():
            return check_live(scope, cli, sid, pid, store, audits)

        src = LiveSource(tk, allow_write=True, rollback_after_verify=True,
                         expected_identity=ident, session_audit=audit, logger=print)
        blank = tk.extract_electrical_context(include_coords=False)
        check = report["preInjection"] = verify_live_identity(src, ident, blank)
        require(check["ok"] and not blank["components"] and not blank["nets"], "not blank/verified")
        engine.dump(out/"preInjection.json", report)
        report["initialization"] = _inject_single_defect(builder, tk, "missing_pullup", print)
        initial = builder.verify()
        engine.dump(out/"initial.json", initial)
        require(initial["erc"]["errorCount"] == 0, "initial ERC failure")
        live = src._ctx()
        require(live == initial["context"], "unstable topology")
        require(verify_live_identity(src, ident, live)["ok"], "post-injection identity")
        require(freeze == configuration()["sha256"], "changed version")
        client.deadline = time.monotonic() + engine.SECONDS
        result = engine.review(src, client, out)
        report["execution"] = result["execution"]
        for field in ("followup", "modelFollowup", "operationReport", "rollbackAfterVerify"):
            report[field] = result.get(field)
        report["transactionOK"] = bool(result["finalized"] and result["execution"].get("ok")
            and result["execution"].get("transactionId") and result["execution"]["status"] == "ROLLED_BACK"
            and result.get("operationReport", {}).get("effectiveDecision") == "finish")
    except Exception as exc:
        report["error"] = repr(exc)
        print(repr(exc))
    finally:
        engine.dump(out/"beforeClose.json", report)
        if sess is not None:
            try:
                rows = [r for r in cli.list_sessions() if r["sessionId"] == sess.session_id]
                require(len(rows) == 1 and rows[0].get("headless") is True
                        and rows[0]["status"] != "closed" and sess.session_id in scope.owned, "owner uncertain")
                if pid:
                    require(current(cli, sess.session_id)["uuid"] == pid, "project changed before close")
                report["close"] = scope.close_owned(cli, sess, verify_identity=ident)
            except Exception as exc:
                report["closeError"] = repr(exc)
        after = report["after"] = scope.audit_sessions(cli)
        report["successful"] = bool(report.get("transactionOK") and report.get("close", {}).get("closedConfirmed")
                                    and after["ok"] and not after["active"])
        report["end"] = time.time()
        engine.dump(out/"copy_report.json", report)
    return 0 if report["successful"] else 5


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--authorize-new-headless-rollback", action="store_true", required=True)
    parser.add_argument("--release", type=Path, required=True)
    args = parser.parse_args()
    require(not any(str(c.get("projectUuid", "")).startswith("offline-id-")
                    for c in _registry_status()["cases"].values()), "offline registry")
    receipt = json.loads(args.release.read_text(encoding="utf8"))
    version = configuration()["sha256"]
    require(receipt["config"] == version and receipt["ready"] is True, "no matching safety and model gate")
    raise SystemExit(run(args.out, version))
