"""Load-specific input filter checks for SpecGuard 09 electrical snapshots."""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "src"))
from lce_specguard.evidence_gate import ContextView, GROUND_NETS, is_capacitor, is_connector
from lce_specguard.facts08 import supply_input_pins


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"重复 JSON 字段 {key}")
        result[key] = value
    return result


def label(value):
    return (isinstance(value, str) and value and value.strip() == value
            and value.isprintable())


def validate(snapshot):
    """Check both representations before ContextView can collapse duplicate keys."""
    require(isinstance(snapshot, dict) and type(snapshot.get("schemaVersion")) is int
            and snapshot["schemaVersion"] == 1, "仅支持 schemaVersion 1 电气快照")
    comps, nets = snapshot.get("components"), snapshot.get("nets")
    require(isinstance(comps, list) and comps and isinstance(nets, list), "缺少器件或网络表")
    refs, endpoints, seen = set(), set(), set()
    by_net = defaultdict(set)
    for comp in comps:
        require(isinstance(comp, dict), "器件记录无效")
        ref = comp.get("designator")
        require(label(ref) and "." not in ref and ref not in refs, f"位号无效或重复 {ref}")
        refs.add(ref)
        require(isinstance(comp.get("otherProperty") or {}, dict), f"{ref} 属性无效")
        pins = comp.get("pins")
        require(isinstance(pins, list) and pins, f"{ref} 缺少引脚")
        for pin in pins:
            require(isinstance(pin, dict) and "net" in pin, f"{ref} 引脚缺少网络字段")
            num = pin.get("pinNumber")
            require(label(num) or type(num) is int, f"{ref} 脚号无效")
            at = f"{ref}.{num}"
            require(at not in endpoints, f"重复引脚 {at}")
            endpoints.add(at)
            require(pin.get("pinName") is None or isinstance(pin["pinName"], str),
                    f"{at} 引脚名称无效")
            if pin["net"] is not None:
                require(label(pin["net"]), f"{at} 网络名无效")
                by_net[pin["net"]].add(at)
    for row in nets:
        require(isinstance(row, dict), "网络记录无效")
        name, pins = row.get("net"), row.get("pins")
        require(label(name) and name not in seen, f"网络名重复或无效 {name}")
        seen.add(name)
        require(isinstance(pins, list) and pins and all(map(label, pins))
                and len(set(pins)) == len(pins) and set(pins) == by_net.get(name),
                f"{name} 的网络成员与器件引脚不一致")
        if "pinCount" in row:
            require(type(row["pinCount"]) is int and row["pinCount"] == len(pins),
                    f"{name} 网络引脚数不符")
    require(seen == set(by_net), "网络表缺失引脚所引用的网络")
    summary = snapshot.get("summary", {})
    require(isinstance(summary, dict), "摘要无效")
    counts = dict(componentCount=len(comps), netCount=len(nets), pinCount=len(endpoints),
                  danglingPinCount=len(endpoints) - sum(map(len, by_net.values())))
    for key, value in counts.items():
        if key in summary:
            require(type(summary[key]) is int and summary[key] == value, f"摘要 {key} 与拓扑不符")
    return ContextView(snapshot)


# Recognize return roles on the load itself. A signal tied low is not a ground pin.
RETURN = re.compile(r"(?:[ADP]?GND|[AD]?VSS[AD]?|0V)(?:_?\d+)?")
ALTERNATE = re.compile(r"ADJ\s*\(\s*GND\s*\)")


def return_path(view, load, rail):
    ref = load["designator"]
    pins = []
    for p in view.pins_of(ref):
        name = (p.get("pinName") or "").upper().strip()
        if RETURN.fullmatch(name):
            role = "return"
        elif ALTERNATE.fullmatch(name):
            role = "alternate"
        else:
            continue
        pins.append(dict(at=f"{ref}.{p['pinNumber']}", pinName=p["pinName"],
                         net=p["net"], role=role))
    pins.sort(key=lambda x: x["at"])
    nets = {p["net"] for p in pins}
    if not pins:
        reason = "no-return-pin"
    elif None in nets:
        reason = "floating-return"
    elif rail in nets:
        reason = "return-on-supply"
    elif len(nets) > 1:
        reason = "multiple-returns"
    elif any(p["role"] == "alternate" and p["net"].upper() not in GROUND_NETS for p in pins):
        reason = "ambiguous-alternate"
    else:
        return pins, next(iter(nets)), None
    return pins, None, reason


def candidates(view, net):
    caps = []
    for ref in sorted(view.net_designators(net)):
        component = view.components[ref]
        if is_connector(ref, component) or not is_capacitor(component):
            continue
        pins = sorted((dict(at=f"{ref}.{p['pinNumber']}", net=p["net"])
                       for p in component["pins"]), key=lambda p: p["at"])
        others = [p for p in pins if p["net"] != net]
        if len(pins) != 2:
            status = "ambiguous-package"
        elif not others:
            status = "both-on-supply"
        elif others[0]["net"] is None:
            status = "floating"
        else:
            status = "connected"
        caps.append(dict(ref=ref, pins=pins, value=component.get("value"), status=status,
                         otherNet=others[0]["net"] if status == "connected" else None))
    return caps


def check_load(view, net, load, caps):
    pins, target, reason = return_path(view, load, net)
    matched, wrong = [], []
    for cap in caps:
        if target and cap["status"] == "connected":
            (matched if cap["otherNet"] == target else wrong).append(cap["ref"])
    if target and not matched and any(c["status"] == "ambiguous-package" for c in caps):
        reason = "ambiguous-package"
    state = "unknown" if reason else ("present" if matched else "missing")
    return dict(at=load["at"], pinName=load["pinName"], returnPins=pins,
                returnNet=target, matched=matched, otherReturns=wrong, state=state, reason=reason)


def inspect_snapshot(raw: bytes):
    view = validate(json.loads(raw, object_pairs_hook=unique_object))
    paths = []
    counts = dict(present=0, missing=0, unknown=0)
    for net in sorted(view.nets):
        entry = sorted(at for at in view.net_members(net)
                       if is_connector(at.split(".")[0], view.components[at.split(".")[0]]))
        if not entry:
            continue
        loads = sorted(supply_input_pins(view, net), key=lambda x: x["at"])
        if not loads:
            continue
        caps = candidates(view, net)
        rows = [check_load(view, net, load, caps) for load in loads]
        for row in rows:
            counts[row["state"]] += 1
        states = {row["state"] for row in rows}
        state = "missing" if "missing" in states else ("unknown" if "unknown" in states else "present")
        paths.append(dict(net=net, entry=entry, capacitors=caps, loads=rows, state=state))
    return dict(version="09.filter.1", inputSha256=hashlib.sha256(raw).hexdigest(),
                mode="offline-rule", executed=False, official=False, counts=counts, paths=paths)


def check_claim(path, claim):
    """Cross-check a single 09 answer without crediting other loads on this rail."""
    row = next((r for r in path["loads"] if r["at"] == claim.get("at")), None)
    if not row:
        return "wrong-endpoint"
    if row["state"] == "unknown":
        return "unresolved"
    expected = ("BYPASS_PRESENT", "1+") if row["state"] == "present" else ("missing_input_capacitor", "0")
    return "consistent" if (claim.get("verdict"), claim.get("count")) == expected else "conflict"
