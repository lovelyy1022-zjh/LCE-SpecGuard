"""任务书04阶段A真实实验 A1-A4（全新独立副本）。证据 logs/semantic_experiments/exp_<stamp>.json。"""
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


def _props(tk, des):
    read = tk.sch_read()
    for c in read.get("components") or []:
        if c.get("designator") == des:
            return c.get("otherProperty") or {}
    return {}


def _remove(tk, des):
    pid = tk._find_component(des)["primitiveId"]
    tk.sch_remove(component_ids=[pid], with_wires=True)
    tk.barriers()


def main() -> int:
    ap = argparse.ArgumentParser(); ap.add_argument("--name", default="tx_sem_base")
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
        evidence["project"] = {"name": b.project_name, "uuid": b.project_uuid}
        ex = PatchExecutor(tk, logger=print)
        E = evidence["experiments"]

        # A1 真缺上拉 -> 补入并语义验证 -> 演示恢复
        print("\n=== A1 缺上拉修复 ===")
        _remove(tk, "R4")
        r = ex.apply([{"op": "add_pullup", "at": "U2.PB6", "to": "3V3", "value": "4.7k", "designator": "R91"}],
                     rollback_after_verify=True,
                     semantic_targets=[{"targetId": "a1-pullup", "category": "missing_pullup", "net": "I2C_SCL", "supplyNet": "3V3"}])
        E["A1"] = {"transactionId": r.get("transactionId"), "status": r.get("status"),
                    "semanticRepairVerified": r.get("verification", {}).get("semanticRepairVerified"),
                    "semanticTargets": r.get("verification", {}).get("semanticVerification", {}).get("targets"),
                    "rollbackVerified": (r.get("rollback") or {}).get("verified"), "pcb": r.get("pcb"),
                    "errors": r.get("errors")}
        print(json.dumps(E["A1"], ensure_ascii=False)[:1800])

        # A2 真网络级缺去耦 -> 补入一颗合格电容 -> 语义验证 -> 恢复
        print("\n=== A2 网络级去耦修复 ===")
        _remove(tk, "C3"); _remove(tk, "C6")
        r = ex.apply([{"op": "add_decoupling", "at": "U2.VDD_1", "to": "GND", "value": "100nF", "designator": "C91"}],
                     rollback_after_verify=True,
                     semantic_targets=[{"targetId": "a2-dec", "category": "missing_decoupling", "net": "3V3"}])
        E["A2"] = {"transactionId": r.get("transactionId"), "status": r.get("status"),
                    "semanticRepairVerified": r.get("verification", {}).get("semanticRepairVerified"),
                    "semanticTargets": r.get("verification", {}).get("semanticVerification", {}).get("targets"),
                    "rollbackVerified": (r.get("rollback") or {}).get("verified"), "pcb": r.get("pcb"),
                    "errors": r.get("errors")}
        print(json.dumps(E["A2"], ensure_ascii=False)[:1800])

        # A3 仅改耐压属性(型号不变)不得获语义通过
        print("\n=== A3 耐压属性假修复反例 ===")
        pre = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
        r = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "25V"}}],
                     semantic_targets=[{"targetId": "a3-rating", "category": "insufficient_voltage_derating",
                                        "designator": "C1", "net": "VBUS", "thresholdV": 7.5}])
        E["A3"] = {"setupTransactionId": pre.get("transactionId"), "setupStatus": pre.get("status"),
                    "transactionId": r.get("transactionId"), "status": r.get("status"),
                    "semanticRepairVerified": r.get("verification", {}).get("semanticRepairVerified"),
                    "semanticTargets": r.get("verification", {}).get("semanticVerification", {}).get("targets"),
                    "ratingAfter": _props(tk, "C1").get("Voltage Rating"), "errors": r.get("errors")}
        print(json.dumps(E["A3"], ensure_ascii=False)[:1800])
    finally:
        out = WS / "logs" / "semantic_experiments" / f"exp_{stamp}.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n证据已写入: {out}")
        cli.close(sess)
    E = evidence.get("experiments", {})
    ok = (E.get("A1", {}).get("semanticRepairVerified") is True and E.get("A1", {}).get("status") == "ROLLED_BACK"
          and E.get("A2", {}).get("semanticRepairVerified") is True and E.get("A2", {}).get("status") == "ROLLED_BACK"
          and E.get("A3", {}).get("semanticRepairVerified") is False and E.get("A3", {}).get("ratingAfter") == "6.3V")
    print("阶段A A1-A3判定:", "PASS" if ok else "CHECK")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
