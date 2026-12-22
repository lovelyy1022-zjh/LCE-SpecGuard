"""任务书03真实编辑器实验 A/B/C（独立副本工程，不碰基准/555）。

用法: python scripts/run_transaction_experiments.py [--keep-project]
证据: logs/transactions/<txid>/ 与 logs/transaction_experiments/exp_<stamp>.json
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path
WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from lce_specguard import LcedaCli  # noqa: E402
from builder import CaseBuilder  # noqa: E402
from build_case1 import CASE1_BOM, build_netlist  # noqa: E402


def _c1_rating(tk):
    read = tk.sch_read()
    for c in read.get("components") or []:
        if c.get("designator") == "C1":
            return (c.get("otherProperty") or {}).get("Voltage Rating")
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="tx_exp_base")
    args = ap.parse_args()
    stamp = int(time.time())
    cli = LcedaCli()
    sess = cli.open_project("sandbox_demo")
    evidence = {"projectBase": args.name, "experiments": {}}
    try:
        b = CaseBuilder(cli, sess.session_id, logger=print)
        b.create_project(args.name, f"{args.name}_{stamp}")
        board = b.create_board()
        if board.get("partCount", 0) != 0:
            raise RuntimeError("目标板非空，拒绝实验")
        tk = b.attach()
        b.place_all(CASE1_BOM)
        build_netlist(b, tk)
        v0 = b.verify()
        evidence["project"] = {"name": b.project_name, "uuid": b.project_uuid}
        evidence["buildErc"] = {k: v0["erc"].get(k) for k in ("passed", "errorCount", "warningCount")}
        print(f"实验基底工程: {b.project_name} uuid={b.project_uuid}")

        from lce_specguard.patch import PatchExecutor
        ex = PatchExecutor(tk, logger=print)

        # --- A 正常修改与恢复 ---
        print("\n=== 实验 A: set_param + 回滚 ===")
        ra = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}],
                      rollback_after_verify=True)
        evidence["experiments"]["A"] = {
            "transactionId": ra.get("transactionId"), "status": ra.get("status"),
            "execution": ra.get("execution"), "verification": {k: ra.get("verification", {}).get(k) for k in ("ercPassed", "netlistReadPassed", "expectedChangesPassed", "semanticRepairVerified")},
            "rollbackVerified": (ra.get("rollback") or {}).get("verified"),
            "rollbackConsistent": (ra.get("rollback") or {}).get("consistent"),
            "pcbImported": (ra.get("pcb") or {}).get("imported"),
            "ratingAfterRollback": _c1_rating(tk),
            "transactionDir": ra.get("transactionDir"),
            "errors": ra.get("errors"),
        }
        print(json.dumps(evidence["experiments"]["A"], ensure_ascii=False))

        # --- B 组合补丁 ---
        print("\n=== 实验 B: 组合补丁 + 回滚 ===")
        rb = ex.apply([
            {"op": "add_pullup", "at": "U2.PB6", "to": "3V3", "value": "4.7k", "designator": "R91"},
            {"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}},
            {"op": "add_decoupling", "at": "U2.VDD_1", "to": "GND", "value": "100nF", "designator": "C91"},
        ], rollback_after_verify=True)
        evidence["experiments"]["B"] = {
            "transactionId": rb.get("transactionId"), "status": rb.get("status"),
            "execution": rb.get("execution"),
            "verification": {k: rb.get("verification", {}).get(k) for k in ("ercPassed", "netlistReadPassed", "expectedChangesPassed")},
            "expectedChanges": rb.get("verification", {}).get("expectedChanges"),
            "rollbackVerified": (rb.get("rollback") or {}).get("verified"),
            "rollbackConsistent": (rb.get("rollback") or {}).get("consistent"),
            "rollbackDifferences": (rb.get("rollback") or {}).get("differences"),
            "pcbImported": (rb.get("pcb") or {}).get("imported"),
            "ratingAfterRollback": _c1_rating(tk),
            "transactionDir": rb.get("transactionDir"),
            "errors": rb.get("errors"),
        }
        print(json.dumps(evidence["experiments"]["B"], ensure_ascii=False)[:3000])

        # --- C 执行后复验阶段注入异常（ERC 抛异常）---
        print("\n=== 实验 C: 第一条真实写入后 ERC 异常注入 ===")
        orig_erc = tk.erc_check
        def boom():
            raise RuntimeError("injected ERC failure (experiment C)")
        tk.erc_check = boom
        try:
            rc = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}],
                          rollback_after_verify=True)
        finally:
            tk.erc_check = orig_erc
        evidence["experiments"]["C"] = {
            "transactionId": rc.get("transactionId"), "status": rc.get("status"),
            "execution": rc.get("execution"),
            "rollbackVerified": (rc.get("rollback") or {}).get("verified"),
            "rollbackConsistent": (rc.get("rollback") or {}).get("consistent"),
            "pcbImported": (rc.get("pcb") or {}).get("imported"),
            "ratingAfterRollback": _c1_rating(tk),
            "transactionDir": rc.get("transactionDir"),
            "errors": rc.get("errors"),
        }
        print(json.dumps(evidence["experiments"]["C"], ensure_ascii=False)[:3000])

        # --- D 普通提交（任务书03A：只写原理图、零隐式 PCB 导入）---
        print("\n=== 实验 D: 普通原理图提交（无回滚模式）===")
        trace_before = len(getattr(tk, "trace", []) or [])
        rd = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
        new_steps = [t.step for t in (getattr(tk, "trace", []) or [])[trace_before:]]
        evidence["experiments"]["D"] = {
            "transactionId": rd.get("transactionId"), "status": rd.get("status"),
            "execution": rd.get("execution"),
            "verification": {k: rd.get("verification", {}).get(k) for k in ("ercPassed", "netlistReadPassed", "expectedChangesPassed")},
            "pcb": rd.get("pcb"),
            "pcbImportStepsInTrace": [s for s in new_steps if "pcb_import" in s],
            "ratingAfterCommit": _c1_rating(tk),
            "transactionDir": rd.get("transactionDir"),
            "errors": rd.get("errors"),
        }
        print(json.dumps(evidence["experiments"]["D"], ensure_ascii=False)[:2500])
    finally:
        out = WS / "logs" / "transaction_experiments" / f"exp_{stamp}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n证据已写入: {out}")
        cli.close(sess)
    exp = evidence["experiments"]
    ok = (len(exp) == 4
          and all(exp[k].get("status") == "ROLLED_BACK" and exp[k].get("rollbackConsistent") for k in ("A", "B", "C"))
          and exp["D"].get("status") == "COMMITTED"
          and exp["D"].get("pcb") == {"requested": False, "imported": False}
          and not exp["D"].get("pcbImportStepsInTrace")
          and exp["D"].get("ratingAfterCommit") == "6.3V")
    print("实验总判定:", "PASS" if ok else "CHECK")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
