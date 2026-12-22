"""Offline semantic preflight for the stored Case 1/2 contexts.

Checks the supply/ground and USB-C claims made by these fixtures. This is a
snapshot audit, not a datasheet review or a substitute for editor verification.
No editor session or network connection is created.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent
CASES = ("case1_clean_mcu", "case2_injected")
GROUND_NAMES = {"GND", "VSS", "VSSA", "AGND", "DGND", "ADJ(GND)"}
GROUND_NETS = {"GND", "AGND", "DGND", "VSS"}
SUPPLY_PATTERN = re.compile(r"(?:VDD(?:A|IO)?|VCC|AVDD|VBAT)(?:_\d+)?\Z")


def audit_context(context: dict) -> dict:
    """Return evidence for fixture contradictions; never infer an NC intention."""
    issues: list[dict] = []
    components = context.get("components")
    if not isinstance(components, list) or not components:
        return {"passed": False, "issues": [{"code": "missing_components"}]}
    by_designator = {c.get("designator"): c for c in components}

    def add(code: str, component: dict, pin: dict, expected: str) -> None:
        issues.append({"code": code, "designator": component.get("designator"),
                       "pin": str(pin.get("pinNumber", "")),
                       "pinName": pin.get("pinName"), "net": pin.get("net"),
                       "expected": expected})

    for component in components:
        for pin in component.get("pins", []):
            name = str(pin.get("pinName") or "").upper()
            net = str(pin.get("net") or "").upper()
            base_name = re.sub(r"_\d+$", "", name)
            if base_name in GROUND_NAMES and net not in GROUND_NETS:
                add("ground_pin_not_on_ground", component, pin, "GND")
            elif SUPPLY_PATTERN.fullmatch(name):
                if not net:
                    add("unconnected_supply_pin", component, pin, "connected supply")
                elif net in GROUND_NETS or net.startswith("I2C_"):
                    add("supply_pin_on_wrong_net", component, pin, "supply, not ground/I2C")
            if component.get("designator") == "J1" and name == "VBUS" and net != "VBUS":
                add("usb_vbus_pin_not_on_vbus", component, pin, "VBUS")

    connector = by_designator.get("J1")
    if connector:
        connector_pins = connector.get("pins", [])
        for required_name in ("VBUS", "GND"):
            if not any(p.get("pinName") == required_name for p in connector_pins):
                issues.append({"code": "missing_usb_supply_pin", "designator": "J1",
                               "pinName": required_name})
        cc_nets = {p.get("pinName"): p.get("net") for p in connector_pins
                   if p.get("pinName") in ("CC1", "CC2")}
        if cc_nets.get("CC1") and cc_nets.get("CC1") == cc_nets.get("CC2"):
            issues.append({"code": "cc_pins_shorted_together", "designator": "J1",
                           "net": cc_nets["CC1"]})
        for name, resistor in (("CC1", "R1"), ("CC2", "R2")):
            cc_pins = [p for p in connector.get("pins", []) if p.get("pinName") == name]
            if not cc_pins:
                issues.append({"code": "missing_cc_pin", "designator": "J1", "pinName": name})
            for pin in cc_pins:
                net = pin.get("net")
                rpins = by_designator.get(resistor, {}).get("pins", [])
                same = [p for p in rpins if net and p.get("net") == net]
                grounded = [p for p in rpins if str(p.get("net") or "").upper() in GROUND_NETS]
                if not net or str(net).upper() in GROUND_NETS or not same or not grounded:
                    add("cc_pulldown_path_missing", connector, pin,
                        f"{name} through {resistor} to GND")

    if not connector:
        issues.append({"code": "missing_usb_connector", "designator": "J1"})
    return {"passed": not issues, "issues": issues}


def audit_snapshots() -> dict:
    records = []
    for case in CASES:
        source = Path("tests") / "cases" / case / "context_snapshot.json"
        raw = (WORKSPACE / source).read_bytes()
        records.append({"case": case, "source": source.as_posix(),
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        **audit_context(json.loads(raw.decode("utf-8")))})
    return {"scope": "stored Case 1/2 supply, ground and USB-C preflight only",
            "datasetValidated": False,
            "note": "Passing these limited checks does not validate the benchmark; I2C roles, "
                    "device ratings, injected defects and editor state require separate verification.",
            "passed": all(r["passed"] for r in records), "cases": records}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="print complete evidence")
    parser.add_argument("--output", type=Path, help="write evidence JSON to this path")
    args = parser.parse_args()
    report = audit_snapshots()
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for case in report["cases"]:
            print(f"{case['case']}: {'PASS' if case['passed'] else 'FAIL'} "
                  f"({len(case['issues'])} fixture contradictions)")
        print("Scope: stored snapshots only; no editor or model was invoked.")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
