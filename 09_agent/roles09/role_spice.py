"""Role-conditioned passive checks. Only fixed labels and numbers leave the extractor."""
from pathlib import Path
import math
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from operating09 import loadspice as old
sys.path.insert(0, str(HERE))

_MAP = {"regulator_input": "decoupling", "regulator_output": "decoupling",
        "cross_rail": "diagnostic", "i2c_pullup": "pullup", "usb_rd": "pulldown",
        "unknown": "diagnostic"}
# Minimum network capacitance (input, output); separate explicit preferred values.
# None means no hard test. Never turn a typical application into a minimum.
_LDO = {
    "AP2112": ((None, None), (None, None), "Diodes DS39724 pp1-2"),
    "AP2127": ((None, 1e-6), (1e-6, None), "Diodes AP2127 p12 X5R/X7R full-temperature profile"),
    "AP7312": ((1e-6, None), (None, 1e-6), "Diodes DS35133 p2"),
    "MIC5225": ((None, 1e-6), (None, 1e-6), "Microchip DS20006683 section 4"),
    "MCP1700": ((None, 1e-6), (None, None), "Microchip DS20001826F p13"),
    "TLV743": ((None, None), (None, 1e-6), "TI TLV743P p4"),
    "TLV700": ((None, 1e-7), (None, None), "TI TLV700 p1"),
    "RP2040": ((1e-6, 1e-6), (1e-6, 1e-6), "RP2040 pp154-155"),
}
_ERRORS = (ArithmeticError, ValueError, LookupError, TypeError, AttributeError, OSError,
           subprocess.SubprocessError)


def _role(role, evidence, preferred=None, condition=None):
    entry = dict(role=role, mapped=_MAP.get(role, role), evidence=evidence)
    if preferred:
        entry["preferredSI"] = preferred
    return entry, condition


def _regulators(devices, rail, ground):
    for ids, pins in devices:
        if not any(n == ground and k in ("GND", "VSS") for k, n in pins):
            continue
        models = {m for m in _LDO for s in ids
                  if re.fullmatch(r"(?:V_?REG_)?" + m + r"(?:[A-Z0-9]*[-_][A-Z0-9./-]+|[0-9]{2,3}P?[A-Z0-9]*|K)?", s)}
        if len(models) > 1:
            continue
        model = next(iter(models), "")
        if not model and not any(re.search(r"(?:^|_)(V_?REG|LDO)(?:_|$)", s) for s in ids):
            continue
        if model == "RP2040":
            inputs = {"VREG_VIN", "VREG_IOVDD"}
            outputs = {"VREG_VOUT"}
        else:
            inputs, outputs = {"VIN", "IN"}, {"OUT", "VOUT", "OUT1", "VOUT1", "OUT2", "VOUT2"}
        src = {n for k, n in pins if k in inputs}
        dst = {n for k, n in pins if k in outputs}
        if src and dst and src.isdisjoint(dst) and rail in src | dst:
            yield model, int(rail in dst)


def _bank(devices, peers, pair, rail, ground):
    regs = list(_regulators(devices, rail, ground))
    if not regs:
        return
    if len({side for _, side in regs}) != 1:
        return _role("decoupling", "shared regulator input and output rail")
    model, side = regs[0]
    name = ("regulator_input", "regulator_output")[side]
    caps = [x for k, ns, x in peers if k == "C" and ns == pair]
    if not model or None in caps or len(set(regs)) > 1:
        return _role(name, "regulator pin; incomplete or mixed bank")
    limits, targets, source = _LDO[model]
    threshold = limits[side]
    target = targets[side] if not caps and len(regs) == 1 else None
    # Legacy regulator load transients have priority whenever applicable.
    c = dict(mode=name, source=source, constrained=bool(threshold), minTotalF=threshold,
             parallelF=sum(caps), parallelCount=len(caps), deltaV=.010, stepA=.001,
             assumptions=["incremental charge test", "nominal capacitors", "regulation loop excluded"])
    if model == "AP2112":
        c["referenceF"] = 1e-6
    if old._voltage(rail):
        c["railV"] = old._voltage(rail)
    if model == "AP2112" and side and len(regs) == 1 and old._voltage(rail):
        c = dict(mode="hold_resistor", source=source, constrained=False, parallelF=sum(caps),
                 railV=old._voltage(rail), resistanceOhm=60.,
                 assumptions=["disabled AP2112 discharge only", "no other loads"])
    return _role(name, source, target, c)


def _bus(signal, devices):
    for ids, pins in devices:
        if not any(k in ("GND", "VSS") and old._ground(n) for k, n in pins):
            continue
        for pin, n in pins:
            if n != signal:
                continue
            for tag, other in (("SDA", "SCL"), ("SCL", "SDA")):
                if (pin == tag or (tag in pin.split("/") and tag in n.upper())) and any(
                        m != n and (k == other or other in k.split("/") or
                                    (k == "SCLK" and "SCL" in m.upper())) for k, m in pins):
                    yield tag, pins


def _shift(devices, peers, rail, signal):
    """Both sides must be recognizable and have their own explicit rail."""
    for ids, pins in devices:
        if "BSS138" not in ids or len(pins) != 3:
            continue
        legs = dict(pins)
        if set(legs) != {"G", "S", "D"} or signal not in (legs["S"], legs["D"]):
            continue
        other = legs["S"] if signal == legs["D"] else legs["D"]
        if other == signal or not all("SDA" in s.upper() for s in (signal, other)):
            continue
        if not any(tag == "SDA" for tag, _ in _bus(legs["S"], devices)):
            continue
        links = [(n, x) for k, ns, x in peers if k == "R" and other in ns for n in ns if n != other]
        if len(links) != 1 or not links[0][1] or any(k == "R" and signal in ns for k, ns, _ in peers):
            continue
        far, r = links[0]
        low, high = (rail, far) if signal == legs["S"] else (far, rail)
        if low != legs["G"] or not 2 < (old._voltage(low) or 0) < (old._voltage(high) or 0) <= 5.5:
            continue
        return dict(mode="translated_sda", source="TI SLVA689A table 2-1; dual pullup KCL",
                    constrained=True, railV=old._voltage(rail), peerV=old._voltage(far),
                    peerOhm=r, assumptions=["one 3mA sink", "both SDA legs at most 0.4 V",
                                           "conducting BSS138", "necessary DC load only"])


def _usb(devices, peers, a, b):
    for ids, pins in devices:
        if "RP2040" not in ids:
            continue
        for chip, port in ((("USB_DP", "USB_D+"), ("DP", "D+", "USB_D+")),
                           (("USB_DM", "USB_D-"), ("DM", "D-", "USB_D-"))):
            if (any(k in chip and n == a for k, n in pins) and
                    any(any("USB" in i for i in model) and any(k in port and n == b for k, n in ps)
                        for model, ps in devices if "RP2040" not in model)
                    and not any(k == "R" and a in ns for k, ns, _ in peers)):
                return _role("series", "RP2040 p13 USB termination", 27.,
                             dict(mode="usb_series", source="RP2040 p13", constrained=True,
                                  nominalOhm=27., assumptions=["1 mA DC probe", "nominal only"]))


def _resolve(facts, parts, ref, p):
    pair = old._pair(p)
    if not pair or not ref.startswith(p["kind"]):
        return _role("unknown", "unverified endpoints")
    devices = list(old._devices(facts))
    peers = list(old._others(parts, ref))
    k = p["kind"]
    if all(old._voltage(n) for n in pair):
        lo, hi = sorted(map(old._voltage, pair))
        if lo != hi and k == "R":
            return _role("cross_rail", "two explicit rails", condition=dict(
                mode="rail_bridge", source="board voltage labels", constrained=False,
                lowV=lo, highV=hi, assumptions=["both rails stiff", "DC only"]))
        return _role("cross_rail", "two explicit non-ground rails")
    for a, b in (pair, pair[::-1]):
        if k == "C" and old._ground(b):
            reg = _bank(devices, peers, pair, a, b)
            if reg:
                return reg
            if any(n == a and pin in ("VCAP", "VBACKUP", "VSTORE", "VSTOR", "CSTORE")
                   for _, pins in devices for pin, n in pins):
                return _role("bulk", "storage or internal capacitance pin")
            if old._voltage(a) or any(n == a and pin in ("VDD", "VCC", "VIN", "AVDD", "DVDD")
                                      for _, pins in devices for pin, n in pins):
                return _role("decoupling", "supply shunt; local versus bulk undecided")
            if any(re.search(r"XTAL|OSC[12]|XIN|XOUT", pin)
                   for _, pins in devices for pin, n in pins if n == a):
                return _role("timing", "oscillator pin")
            if any(kind == "R" and a in ns for kind, ns, x in peers if x):
                return _role("filter", "shunt with resistive neighbour")
        if k == "R":
            usb = _usb(devices, peers, a, b)
            if usb:
                return usb
            v = old._voltage(a)
            if v:
                condition = _shift(devices, peers, a, b)
                if condition:
                    return _role("i2c_pullup", condition["source"], condition=condition)
                for tag, pins in _bus(b, devices):
                    if not any(n == a and pin in ("VCC", "VDD", "VDDIO", "VIO", "V+", "DOVDD")
                               for pin, n in pins):
                        continue
                    same = [x for kind, ns, x in peers if kind == "R" and ns == pair]
                    caps = [x for kind, ns, x in peers if kind == "C" and b in ns and any(map(old._ground, ns))]
                    condition = None
                    if (2 < v <= 5.5 and None not in same+caps and (tag == "SDA" or caps)
                            and not any(t == "R" and b in ns and ns != pair for t, ns, _ in peers)):
                        condition = dict(mode="i2c", source="TI SLVA689A table 2-1", constrained=True,
                                         pin=tag, railV=v, sameOhm=same, shuntF=sum(caps),
                                         pinTestF=0., maxRiseS=1e-6, assumptions=[
                                             "I2C standard mode", "known shunt capacitance only"])
                    return _role("i2c_pullup", "bus pin and supply", condition=condition)
            if any(any(i.startswith("LED") for i in ids) and any(n == b for _, n in pins)
                   for ids, pins in devices) and not (old._ground(b) or old._voltage(b)):
                return _role("led", "LED terminal")
    leg = old._condition(facts, parts, ref, p, "diagnostic")
    modes = {"usb_rd": "usb_rd", "i2c": "i2c_pullup", "divider": "divider", "lowpass": "filter",
             "rc_resistor": "series"}
    if leg and leg["mode"] in modes:
        return _role(modes[leg["mode"]], leg["source"], 5100. if leg["mode"] == "usb_rd" else None)
    if k == "R":
        if any(old._ground(n) for n in pair) and not any(old._voltage(n) for n in pair):
            return _role("pulldown", "signal to ground")
        if any(old._voltage(n) for n in pair) and not any(old._ground(n) for n in pair):
            return _role("pullup", "signal to supply")
    if k == "C" and old._condition(facts, parts, ref, p, "coupling"):
        return _role("coupling", "series path and shunt load")
    return _role("unknown", "insufficient topology")


def identify(facts, parts, ref, p):
    try:
        return _resolve(facts, parts, ref, p)[0]
    except _ERRORS:
        return _role("unknown", "incomplete evidence")[0]


def _deck(c, xs):
    mode = c["mode"]
    if mode in ("hold_resistor", "i2c"):
        return old._deck(c, xs)
    lines = ["Operating role test", ".options reltol=1e-6 abstol=1e-16 chgtol=1e-20"]
    rows, reads, times = [], [], []
    for i, x in enumerate(xs):
        node = "n%d" % i
        issues = []
        if mode == "translated_sda":
            pair = [(c["railV"], x), (c["peerV"], c["peerOhm"])]
            for j, (v, r) in enumerate(pair):
                lines += [f"V{i}a{j} p{i}a{j} 0 {v}", f"R{i}a{j} p{i}a{j} {node} {r}"]
            lines += [f"Vs{i} {node} 0 .4"]
            reads.append(f".meas tran sink_a{i} find i(Vs{i}) at=1u")
            y = dict(sink_a=sum((v-.4)/r for v, r in pair))
            if y["sink_a"] > .003*(1+1e-12):
                issues.append("combined_sink")
        elif mode == "rail_bridge":
            lines += [f"Vs{i} 0 {node} {c['lowV']-c['highV']}", f"R{i} {node} 0 {x}"]
            reads.append(f".meas tran current_a{i} find i(Vs{i}) at=1u")
            y = dict(current_a=(c["highV"]-c["lowV"])/x)
        elif mode == "usb_series":
            lines += [f"I{i} 0 {node} 1m", f"R{i} {node} 0 {x}"]
            reads.append(f".meas tran drop_v{i} find v({node}) at=1u")
            y = dict(drop_v=.001*x)
            if not math.isclose(x, c["nominalOhm"], rel_tol=1e-10):
                issues.append("nominal_termination")
        else:
            total = x + c["parallelF"]
            lines += [f"I{i} 0 {node} {c['stepA']}", f"C{i} {node} 0 {total} IC=0"]
            reads.append(f".meas tran charge_s{i} when v({node})={c['deltaV']} rise=1")
            y = dict(charge_s=c["deltaV"]*total/c["stepA"])
            times.append(y["charge_s"])
            if c["minTotalF"] and total < c["minTotalF"]*(1-1e-12):
                issues.append("insufficient_bank")
        rows.append(dict(value=x, analytic=y, violations=issues))
    times = times or [1e-6]
    lines.append(f".tran {min(times)/200:.16e} {max(times)*2:.16e} 0 {max(times)/100:.16e} uic")
    return ("\n".join(lines+reads+[".end", ""])).encode("ascii"), rows


def evaluate(facts, parts, ref, p, role, values, folder):
    """A legacy-compatible check. Diagnostic dispatches by observed topology."""
    out = dict(grounded=False, constrained=False, complete=False, allowed=[], runs=0,
               cacheHits=0, batches=0, results=[], condition={}, reason="bad_input_or_range")
    batch = dict(runs=0, cacheHits=0)
    try:
        kind = p["kind"]
        mapped = _MAP.get(role, role)
        if (kind not in old.sc.ROLES or mapped not in old.sc.ROLES[kind] or not ref.startswith(kind)
                or not isinstance(values, list) or not 1 <= len(values) <= 12
                or not all(type(v) in (float, int) and old.sc.RANGE[kind][0] <= v <= old.sc.RANGE[kind][1]
                           for v in values)):
            return out
        info, c = _resolve(facts, parts, ref, p)
        matched = mapped in ("diagnostic", info["mapped"]) or (
            mapped == "bulk" and info["mapped"] == "decoupling")
        if not matched or not c:
            return old.evaluate(facts, parts, ref, p, mapped, values, folder)
        # Keep earlier operating transients and stricter sensor evidence where available.
        legacy = old._condition(facts, parts, ref, p, mapped)
        if legacy and (legacy["mode"] == "i2c" and c["mode"] != "translated_sda"
                       or legacy["mode"] == "hold_current" and legacy["constrained"]):
            return old.evaluate(facts, parts, ref, p, mapped, values, folder)
        xs = list(dict.fromkeys(map(float, values)))
        out.update(grounded=True, constrained=c["constrained"], condition=c, count=len(xs))
        deck, rows = _deck(c, xs)
        keys = [key+str(i) for i, row in enumerate(rows) for key in row["analytic"]]
        raw = old.sc._measure(Path(folder), deck, keys, batch, out)
        for i, row in enumerate(rows):
            row["measured"] = {key: raw[key+str(i)] for key in row["analytic"]}
            if not all(math.isclose(row["measured"][key], y, rel_tol=.001)
                       for key, y in row["analytic"].items()):
                out["reason"] = "solver_disagreement"
                return out
            row["passed"] = not row["violations"]
        out.update(complete=True, results=rows, allowed=[r["value"] for r in rows if r["passed"]],
                   reason="constrained" if c["constrained"] else "response_only")
    except _ERRORS as exc:
        out["reason"] = "failed_" + type(exc).__name__
    finally:
        out.update(batches=batch["runs"], runs=batch["runs"]*out.get("count", 0),
                   cacheHits=batch["cacheHits"]*out.get("count", 0))
        if "simulator" in batch:
            out["simulator"] = batch["simulator"]
    return out
