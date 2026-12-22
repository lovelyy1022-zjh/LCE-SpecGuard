"""任务书04阶段B真实实验：显式PCB同步核验 + 故障注入隔离（一次性独立副本）。"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path
WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from lce_specguard import LcedaCli  # noqa: E402
from lce_specguard.patch import PatchExecutor  # noqa: E402
from builder import CaseBuilder  # noqa: E402
from build_case1 import CASE1_BOM, build_netlist  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--name", default="tx_pcb_base")
    args = ap.parse_args()
    stamp = int(time.time())
    cli = LcedaCli(); sess = cli.open_project("sandbox_demo")
    evidence = {"projectBase": args.name, "experiments": {}}
    try:
        b = CaseBuilder(cli, sess.session_id, logger=print)
        b.create_project(args.name, f"{args.name}_{stamp}")
        board = b.create_board()
        if board.get("partCount", 0) != 0:
            raise RuntimeError("目标板非空")
        tk = b.attach()
        b.place_all(CASE1_BOM)
        build_netlist(b, tk)
        tk.barriers()
        evidence["project"] = {"name": b.project_name, "uuid": b.project_uuid, "pcbUuid": tk.pcb_uuid}
        ex = PatchExecutor(tk, logger=print)
        E = evidence["experiments"]

        # B1 正常显式同步：先以普通提交制造原理图变更（改 C1 耐压属性），再显式同步
        print("\n=== B1 正常显式同步 ===")
        r = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
        tid = r.get("transactionId")
        E["B1_schematicTx"] = {"transactionId": tid, "status": r.get("status")}
        try:
            base_fp = tk.capture_pcb_baseline(tid)
            E["B1_schematicTx"]["pcbBaselineFingerprint"] = base_fp
        except Exception as exc:  # noqa: BLE001
            E["B1_schematicTx"]["captureError"] = str(exc)
        try:
            out = tk.pcb_import_changes(tid)
            E["B1"] = {"syncResponseOk": out.get("ok"), "ticket": tid}
        except Exception as exc:  # noqa: BLE001
            E["B1"] = {"syncError": str(exc), "ticket": tid}
        # 同步证据文件
        ev_file = WS / "logs" / "transactions" / str(tid) / "pcb_sync.json"
        sync_rec = (json.loads((WS / "logs" / "transactions" / str(tid) / "transaction.json").read_text(encoding="utf-8")) or {}).get("pcbSync") or {}
        E["B1"]["pcbSync"] = {k: sync_rec.get(k) for k in ("imported", "syncUnknown", "failed", "syncVerified", "pcbFingerprintBefore", "pcbFingerprintAfter", "drcNewCount")}
        if ev_file.is_file():
            ev = json.loads(ev_file.read_text(encoding="utf-8"))
            E["B1"]["expectedPcbChanges"] = ev.get("expectedPcbChanges")
            E["B1"]["pcbDiffSummary"] = {k: ev.get("pcbDiff", {}).get(k) for k in ("addedComponents", "removedComponents", "padNetChanges", "netNamesAdded", "padMappingAvailable")}
            drc = ev.get("drcDiff") or {}
            E["B1"]["drc"] = {"available": drc.get("available"), "before": drc.get("beforeCount"), "after": drc.get("afterCount"),
                               "newRules": sorted({x.get("rule") for x in (drc.get("new") or [])}), "newCount": len(drc.get("new") or [])}
        pcb_after = tk.pcb_read()
        E["B1"]["pcbComponentCountAfter"] = (pcb_after.get("counts") or {}).get("components")
        print(json.dumps(E["B1"], ensure_ascii=False)[:2600])

        # B2 故障注入：真实导入后包装器抛异常 -> 未知隔离
        print("\n=== B2 同步后异常注入 ===")
        r2 = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "10V"}}])
        tid2 = r2.get("transactionId")
        try:
            tk.capture_pcb_baseline(tid2)
        except Exception as exc:  # noqa: BLE001
            E["B2_captureError"] = str(exc)
        orig_call = tk._call
        def wrap(step, js, args=None, timeout_ms=180000):
            out = orig_call(step, js, args, timeout_ms)
            if "pcb_import" in step:
                raise RuntimeError("injected timeout AFTER real import call")
            return out
        tk._call = wrap
        try:
            tk.pcb_import_changes(tid2)
            E["B2"] = {"unexpected": "no error"}
        except Exception as exc:  # noqa: BLE001
            E["B2"] = {"ticket": tid2, "error": str(exc)[:300]}
        finally:
            tk._call = orig_call
        from lce_specguard.transaction import blocking_transactions
        blockers = blocking_transactions(tk._tx_store(), tk._identity_full())
        E["B2"]["blockingCount"] = len(blockers)
        E["B2"]["blockingIds"] = [x.get("transactionId") for x in blockers]
        print(json.dumps(E["B2"], ensure_ascii=False)[:2000])
    finally:
        out = WS / "logs" / "pcb_experiments" / f"exp_{stamp}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n证据已写入: {out}")
        cli.close(sess)
    E = evidence.get("experiments", {})
    b1 = E.get("B1", {})
    ok = (b1.get("syncResponseOk") is True and (b1.get("pcbSync") or {}).get("syncVerified") is True
          and E.get("B2", {}).get("blockingCount", 0) >= 1)
    print("阶段B判定:", "PASS" if ok else "CHECK")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
