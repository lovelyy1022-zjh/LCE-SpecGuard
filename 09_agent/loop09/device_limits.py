"""Pin and topology conditioned passive checks. No archive, model or test IDs.

Only a prescribed nominal in a confirmed operating topology can set supported.
Limits with unknown operating state are reported separately as conditional.
All capacitances are pF, resistances ohms, times ns unless noted.
"""
import math
import re

from loop_inputs import analyze
from rated_guard import rated
from recover_slot import power, reset_bus, estimate
from vacancy import anchors, ground


def disputed(doc):
    """Unmatched logical pins and physical pads cannot witness a repair."""
    _, elements, _, wanted, actual, _ = anchors.connectivity(anchors.electrical_data(doc))
    bad = set()
    for key in wanted.keys() | actual.keys():
        nets = [n for n, _ in actual[key]]
        if key[0] not in elements or key not in wanted or nets != [wanted[key]]:
            bad.update(nets)
            if key in wanted:
                bad.add(wanted[key])
    return bad


def wires(p):
    return {net for net, actual in p["pads"].values()}


def joined(p):
    return (len(wires(p)) == 2 and not p["ambiguous"]
            and all(net and actual == [net] for net, actual in p["pads"].values()))


def value(p):
    a, b = (rated(p[key], p["kind"]) for key in ("sch", "pcb"))
    if a and a == b and joined(p) and 0 <= a[0] <= 10**15:
        return float(a[0])
    return None


def _models(name, mark, expr):
    return any(re.fullmatch(expr, code.upper()) for code in (name, mark))


def _pin(pins, *names):
    nets = {n for p, n in pins if p.upper() in names}
    return next(iter(nets)) if len(nets) == 1 else None


def _usb(devices, a, b):
    """Require the proper connector polarity and distinct route nets at the MCU."""
    for ds, mark, pins in devices:
        if (not _models(ds, mark, r"RP2040(?:[-_]QFN56)?")
                or (mark and not _models("", mark, r"RP2040(?:[-_]QFN56)?"))):
            continue
        dp, dm = _pin(pins, "USB_DP"), _pin(pins, "USB_DM")
        if not dp or not dm or dp == dm or a not in (dp, dm) or b in (dp, dm):
            continue
        for name, _, con in devices:
            if "USB" not in name.upper() or con is pins:
                continue
            cp = _pin(con, "D+", "DP", "USB_DP", "D_P")
            cm = _pin(con, "D-", "DM", "USB_DM", "D_N")
            if cp and cm and len({dp, dm, cp, cm}) == 4 and b == (cp if a == dp else cm):
                if (all(not ground(n) and not power(n) for n in (cp, cm, dp, dm))
                        and sum(n in (a, b) for _, _, v in devices for _, n in v) == 2):
                    return True
    return False


def _boost(devices, rest, n, g, pins):
    """Look for the boost input resistor, inductor and rectifier in AVR188."""
    sw, out = _pin(pins, "LSW"), _pin(pins, "VCC")
    sources = [(p, next(iter(wires(p)-{n}))) for p in rest if p["kind"] == "R"
               and n in wires(p) and joined(p)]
    if len(sources) != 1 or not sw or not out:
        return None
    r, supply = sources[0]
    if len({sw, out, n, supply, g}) != 5 or ground(supply):
        return None
    diode = any(_pin(t, "A", "+") == sw and _pin(t, "K", "C", "-") == out
                for _, _, t in devices)
    coil = any({v for _, v in t} == {supply, sw}
               and re.fullmatch(r"\d+(?:\.\d+)?[uµμ]H?", v, re.I)
               for _, v, t in devices)
    return value(r) if diode and coil else None


def _crystal(devices, rest, n, g):
    for ds, _, pins in devices:
        if not re.search(r"CRYSTAL|XTAL", ds.upper()):
            continue
        pair = {v for _, v in pins if not ground(v)}
        if len(pair) != 2 or n not in pair:
            continue
        if not any({net for pin, net in ports
                    if re.search(r"(?:^|/)(?:XTAL[12]|OSC[12]|OSC_IN|OSC_OUT|XIN|XOUT)(?:/|$)",
                                 pin.upper())} == pair
                   for _, _, ports in devices if ports is not pins):
            continue
        peers = [value(p) for p in rest if p["kind"] == "C" and wires(p) == (pair-{n}) | {g}]
        if len(peers) == 1 and peers[0] and 0 < peers[0] <= 100:
            return peers[0]
    return None


def rules(facts, parts, ref, kind, nets, q=None):
    """Analyze either an existing component or a hypothetical empty landing."""
    if len(set(nets)) != 2:
        return []
    devices = facts["devices"]
    rest = [p for key, p in parts.items() if ref != key]
    rows = []

    def emit(mode, source, **info):
        row = dict(ref=ref, mode=mode, source=source, violation=False, supported=False,
                   measuredNominal=q, unit="ohm" if kind == "R" else "pF")
        row.update(info)
        rows.append(row)

    parallel = [p for p in rest if p["kind"] == kind and wires(p) == set(nets)]
    for a, b in (nets, tuple(reversed(nets))):
        if kind == "R" and not any(wires(p) & set(nets) for p in rest) and _usb(devices, a, b):
            emit("usb_series", "RP2040_2.4.1", supported=True, nominal=27,
                 violation=q is not None and q != 27)
        volts = power(b)
        if kind == "R" and q is not None and not parallel and not any(a in wires(p) for p in rest):
            # Evaluate only at the tabulated test current, never assume the
            # forward drop remains constant to solve a different operating point.
            for ds, mark, pins in devices:
                if not _models(ds, mark, "WP7113ID"):
                    continue
                anode, cathode = _pin(pins, "A", "+"), _pin(pins, "K", "C", "-")
                if not anode or not cathode or len({anode, cathode, b}) != 3:
                    continue
                v = (volts if anode == a and ground(cathode) else
                     power(anode) if cathode == a and ground(b) else None)
                if v and sum(n == a for _, _, others in devices for _, n in others) == 1:
                    emit("led_series", "WP7113ID_14A", railV=v, testMA=10,
                         typicalVf=1.9, maxVf=2.3, assumption="25C_test_point",
                         marginTypicalV=round(v - .010*q - 1.9, 4),
                         marginHighVfV=round(v - .010*q - 2.3, 4))
        if kind == "R" and volts and not parallel and reset_bus(devices, b, a):
            plan = estimate(volts)
            emit("isp_reset", "assumed_budget", hypothesis=plan["chosen"], railV=volts,
                 lowOhms=plan["lowOhms"], highOhms=plan["highOhms"],
                 conditional=q is not None and not plan["lowOhms"] <= q <= plan["highOhms"],
                 feasible=len(plan["alternatives"]), sinkMA=1, leakageUA=25, highFraction=.9)
        if kind == "R" and volts and volts > 2 and not parallel:
            for _, _, ports in devices:
                sda, scl = _pin(ports, "SDA"), _pin(ports, "SCL")
                if not sda or not scl or len({sda, scl, b}) != 3 or a not in (sda, scl):
                    continue
                lo = (volts - .4) / .003
                alt = next(n for n in (sda, scl) if n != a)
                peers = [value(p) for p in rest if p["kind"] == "R" and wires(p) == {alt, b}]
                twin = peers[0] if len(peers) == 1 else None
                emit("i2c_pullup", "SLVA689A", railV=volts, lowOhms=round(lo, 3),
                     conditional=q is not None and q < lo, assumedSinkMA=3,
                     hypothesis=twin if twin and twin >= lo else None,
                     maxLoadPF={m: min(400, round(t * 1000 / (.8473 * q), 3)) if q else None
                                for m, t in (("standard", 1000), ("fast", 300))})
                break
        if not ground(b) or ground(a):
            continue
        for ds, mark, pins in devices:
            if kind == "R" and not parallel and re.search("USB|TYPE.?C", ds.upper()):
                cc = (_pin(pins, "CC1"), _pin(pins, "CC2"))
                if None in cc or len({*cc, b}) != 3 or a not in cc:
                    continue
                if any(n in cc for _, _, other in devices if other is not pins for _, n in other):
                    continue
                alt = next(n for n in cc if n != a)
                mates = [value(p) for p in rest if p["kind"] == "R" and wires(p) == {alt, b}]
                if len(mates) == 1 and mates[0] and 4080 <= mates[0] <= 6120:
                    emit("type_c_rd", "AN5225", recommendation=5100, mateOhms=mates[0],
                         conditional=q is not None and not 4080 <= q <= 6120,
                         minOhms=4080, maxOhms=6120, assumption="passive_sink")
            if kind != "C" or not any(n == b and p.upper() in {"VSS", "GND", "AGND"}
                                      for p, n in pins):
                continue
            dedicated = (sum(n == a for _, _, ports in devices for _, n in ports) == 1
                         and not any(a in wires(p) for p in rest))
            if dedicated and _models(ds, mark, "FT232R[LQ]?") and _pin(pins, "3V3OUT") == a:
                emit("usb_ldo", "FT232R_3", recommendation=100000,
                     conditional=q is not None and q != 100000)
            if dedicated and _models(ds, mark, r"PIC18F(?:2455|2550|4455|4550)(?:-[A-Z/]+)?"):
                if _pin(pins, "VUSB") == a:
                    emit("vusb", "DS39632E", recommendation=220000, assumption="VREGEN_on",
                         minPF=176000, maxPF=264000, conditional=q is not None and not 176000 <= q <= 264000)
            if not parallel and _models(ds, mark, "ATTINY43U(?:-[A-Z]+)?") and _pin(pins, "VBAT") == a:
                r = _boost(devices, rest, a, b, pins)
                if r and r <= 22000:
                    emit("boost_vbat_rc", "AVR188_8.1", recommendation=100000, resistorOhms=r,
                         maxPF=1000000, conditional=q is not None and (not q or q > 1000000),
                         cutoffHz=round(1e12/(2*math.pi*r*q), 2) if q else None)
            if _models(ds, mark, r"TLV700(?:\d{2}[A-Z]*)?") and _pin(pins, "OUT", "VOUT") == a:
                caps = [q] + [value(p) for p in parallel]
                total = sum(caps) if None not in caps else None
                emit("ldo_bank", "TLV700_13", minEffectivePF=100000, maxEsrMilliohmExclusive=200,
                     totalPF=total, conditional=total is not None and total < 100000,
                     assumption="bias_temperature_esr_unknown")
        if kind == "C" and not parallel:
            other = _crystal(devices, rest, a, b)
            if other:
                emit("xtal_load", "AN2867_3.3", hypothesis=other, assumption="balanced_load",
                     seriesPF=round(q*other/(q+other), 5) if q else None,
                     strayPF=None, requiredLoadPF=None)
    return rows


def scan(data):
    facts, parts, doc = analyze(data)
    bad = disputed(doc)
    rows = []
    for ref, part in parts.items():
        q = value(part)
        if q is not None and not bad.intersection(wires(part)):
            rows.extend(rules(facts, parts, ref, part["kind"], sorted(wires(part)), q))
    return rows
