"""Local counterfactual circuits from observable EAGLE neighbours. No board strings in SPICE."""
import math
from pathlib import Path
import re
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "inverse09"), str(HERE.parents[1] / "src")]
from lce_specguard.field_constraints import quantity
import spicecheck as sc


def _ground(n):
    return n.upper() in ("GND", "AGND", "DGND", "PGND", "0V", "0")


def _voltage(n):
    """Only explicit rail markings. VCC, VIN, VBUS and signal suffixes are ambiguous."""
    m = re.fullmatch(r"\+?(?:VCC_|VDD_)?(?:(\d{1,2}(?:\.\d{1,3})?)V|(\d{1,2})V(\d{1,3}))", n.upper())
    if m:
        v = float(m[1] or m[2] + "." + m[3])
        if .5 <= v <= 48:
            return v


def _pair(p):
    nets = [net for net, actual in p["pads"].values() if net and actual == [net]]
    if len(set(nets)) == len(p["pads"]) == 2 and not p.get("ambiguous"):
        return tuple(sorted(nets))


def _others(parts, ref):
    # Even an unparseable marking on a known parallel branch precludes a definite sum.
    for name, p in parts.items():
        if name == ref or p.get("kind") not in ("R", "C"):
            continue
        pair = _pair(p)
        if pair:
            k = p["kind"]
            q = quantity(p.get("sch"), k)
            v = float(q) * (1 if k == "R" else 1e-12) if q else 0
            valid = sc.RANGE[k][0] <= v <= sc.RANGE[k][1] and q == quantity(p.get("pcb"), k)
            yield k, pair, v if valid else None


def _devices(facts):
    for model, value, pins in facts.get("devices", []):
        if not isinstance(pins, list):
            continue
        flat = [(str(pin).upper().split("@")[0], n) for pin, n in pins]
        ids = {s.upper() for s in (model, value) if isinstance(s, str)}
        yield ids, flat


def _condition(facts, parts, ref, p, role):
    pair = _pair(p)
    if not pair:
        return
    peers = list(_others(parts, ref))
    devices = list(_devices(facts))

    def branches(node, k):
        for kind, (a, b), x in peers:
            if kind == k and node in (a, b):
                yield (b if a == node else a), x

    def shunt(node, k):
        return [x for n, x in branches(node, k) if _ground(n)]

    def parallel(a, b, k):
        return [x for n, x in branches(a, k) if n == b]

    for a, b in (pair, pair[::-1]):
        v = _voltage(a)
        if p["kind"] == "R":
            if _ground(a) and role in ("pulldown", "diagnostic") and not list(branches(b, "R")):
                for ids, pins in devices:
                    if not any(re.search(r"USB[ _-]*(?:TYPE[ _-]*)?C\b", s) for s in ids):
                        continue
                    cc = [n for pin, n in pins if pin in ("CC1", "CC2")]
                    if len(cc) == len(set(cc)) == 2 and b in cc and ("GND", a) in pins:
                        other = next(n for n in cc if n != b)
                        twin = parallel(other, a, "R")
                        if (len(twin) == 1 and twin[0] and 4080 <= twin[0] <= 6120
                                and len(list(branches(other, "R"))) == 1
                                and sum(b in [n for _, n in ps] for _, ps in devices) == 1):
                            return dict(mode="usb_rd", source="ST AN5225 p10", constrained=True,
                                        stimulusV=5., upperOhm=56000., peerOhm=twin[0],
                                        assumptions=["passive sink", "external default Rp at 5 V"])
            if v and not _ground(b) and role in ("pullup", "diagnostic"):
                same = parallel(b, a, "R")
                if len(same) != len(list(branches(b, "R"))) or None in same:
                    continue
                for ids, pins in devices:
                    pin = next((k for k, net in pins if k in ("SDA", "SCL") and net == b), "")
                    if not pin or not {"SDA", "SCL"} <= {k for k, _ in pins}:
                        continue
                    if not any(k in ("VCC", "VDD", "VDDIO", "VIO") and n == a for k, n in pins):
                        continue
                    if not any(k in ("GND", "VSS") and _ground(n) for k, n in pins):
                        continue
                    caps = shunt(b, "C")
                    if None in caps:
                        continue
                    sensor = "MAX30105" in ids and v == 1.8 and ("VDD", a) in pins
                    if not sensor and not 2 < v <= 5.5:
                        continue
                    # Generic bus uses only a known lower bound on capacitive loading.
                    c = sum(caps)
                    if not c and not sensor and pin == "SCL":
                        continue
                    return dict(mode="i2c", source=("MAX30105 pp2,4,5" if sensor else "TI SLVA689A table 2-1"),
                                constrained=(pin == "SDA" or bool(c)), pin=pin, railV=v,
                                sameOhm=same, shuntF=c, pinTestF=10e-12 if sensor else 0.,
                                maxRiseS=300e-9 if sensor else 1e-6,
                                assumptions=["I2C operation", "no trace or external capacitance",
                                             "pin test load only for identified sensor"])
            if role in ("divider", "pullup", "pulldown", "diagnostic"):
                # Require exactly two arms at the midpoint, with numeric supply and ground.
                near = list(branches(b, "R"))
                if len(near) == 1 and near[0][1] and not (_ground(b) or _voltage(b)):
                    n, r = near[0]
                    if (v and _ground(n)) or (_ground(a) and _voltage(n)):
                        return dict(mode="divider", source="board resistor and named rail",
                                    constrained=False, railV=v or _voltage(n), peerOhm=r,
                                    upperTarget=bool(v), assumptions=["high impedance tap"])
            if role in ("pullup", "pulldown", "series", "diagnostic"):
                caps = shunt(b, "C")
                if (caps and None not in caps and not list(branches(b, "R"))
                        and not (_ground(b) or _voltage(b))
                        and (role != "pullup" or v) and (role != "pulldown" or _ground(a))):
                    return dict(mode="rc_resistor", source="board shunt capacitors",
                                constrained=False, shuntF=sum(caps), railV=v,
                                assumptions=["normalized isolated RC response"])
        elif _ground(b) and role in ("decoupling", "bulk", "diagnostic") and v:
            caps = parallel(a, b, "C")
            if None in caps:
                continue
            base = dict(railV=v, parallelF=sum(caps), assumptions=[
                "source interruption", "only stated load", "ideal parallel capacitors"])
            for ids, pins in devices:
                if ("GND", b) not in pins:
                    continue
                if "MAX30105" in ids and ("VDD", a) in pins and v == 1.8:
                    return dict(base, mode="hold_current", source="MAX30105 p2",
                                constrained=False, currentA=.0006, profile="215us 50sps typical, VLED=5V")
                if ("RP2040" in ids and ("VREG_VOUT", a) in pins and ("DVDD", a) in pins
                        and 1 <= v <= 1.3):
                    return dict(base, mode="hold_current", source="RP2040 pp154-155",
                                constrained=True, currentA=.1, minTotalF=1e-6,
                                profile="regulator rated-load stress, placement unknown")
                if (any(re.fullmatch(r"TLV700\d{2}[A-Z0-9-]*", i) for i in ids)
                        and any(k in ("OUT", "VOUT") and n == a for k, n in pins)):
                    return dict(base, mode="hold_current", source="TI TLV700 p1",
                                constrained=True, currentA=.2, minTotalF=1e-7,
                                profile="regulator rated-load stress, no DC bias derating")
            loads = parallel(a, b, "R")
            if loads and None not in loads:
                return dict(base, mode="hold_resistor", source="board DC shunt",
                            constrained=False, resistanceOhm=1/sum(1/r for r in loads))
        elif _ground(b) and not v and role in ("filter", "timing", "diagnostic"):
            resistors = list(branches(a, "R"))
            caps = parallel(a, b, "C")
            if len(resistors) == 1 and resistors[0][1] and None not in caps:
                return dict(mode="lowpass", source="board RC leg", constrained=False,
                            resistanceOhm=resistors[0][1], parallelF=sum(caps),
                            assumptions=["normalized time constant", "other nodes AC grounded"])
        elif not (_ground(a) or _ground(b) or v or _voltage(b)) and role == "coupling":
            loads = shunt(b, "R")
            if (len(loads) == 1 and loads[0] and len(list(branches(b, "R"))) == 1
                    and not shunt(a, "R") and not list(branches(b, "C"))):
                return dict(mode="highpass", source="board AC load", constrained=False,
                            resistanceOhm=loads[0], assumptions=["normalized ideal source step"])


def _deck(c, values):
    """One isolated subcircuit per value. Only internally generated names and numbers."""
    # A 5% exponential drop needs finer interpolation than a full time constant.
    trtol = ".01" if c["mode"] == "hold_resistor" else ".5"
    lines = ["Operating limits", f".options reltol=1e-6 abstol=1e-16 trtol={trtol} chgtol=1e-20"]
    durations, reads, rows = [], [], []
    mode = c["mode"]
    for i, x in enumerate(values):
        n, power = "n%d" % i, "p%d" % i
        y = {}
        reasons = []
        direct = None
        if mode in ("divider", "usb_rd"):
            if mode == "usb_rd":
                top, low, v = c["upperOhm"], x, c["stimulusV"]
                if not 4080 <= x <= 6120:
                    reasons.append("rd_tolerance")
            else:
                top, low = (x, c["peerOhm"]) if c["upperTarget"] else (c["peerOhm"], x)
                v = c["railV"]
            lines += [f"V{i} {power} 0 {v}", f"Rt{i} {power} {n} {top}", f"Rb{i} {n} 0 {low}"]
            direct = ("tap_v", "v(" + n + ")", v*low/(top+low))
        elif mode == "i2c":
            v = c["railV"]
            r = 1/(1/x + sum(1/q for q in c["sameOhm"]))
            if c["pin"] == "SDA":
                # DC pull-up load at the specified VOL test point.
                lines += [f"Vs{i} 0 s{i} {-(v-.4)}", f"Rs{i} s{i} 0 {r}"]
                direct = ("sink_a", f"i(Vs{i})", (v-.4)/r)
                if direct[-1] > .003*(1+1e-12):
                    reasons.append("sink_test")
            cap = c["shuntF"] + c["pinTestF"]
            if cap:
                lines += [f"V{i} {power} 0 {v}", f"R{i} {power} {n} {r}", f"C{i} {n} 0 {cap} IC=0"]
                durations.append(r*cap)
                y["rise_s"] = math.log(7/3)*r*cap
                reads += [f".meas tran rise_s{i} trig v({n}) val={.3*v} rise=1 "
                          f"targ v({n}) val={.7*v} rise=1"]
                # Omitted parasitics can only slow the edge. Do not use the datasheet
                # pin test value as a guaranteed lower bound for disqualification.
                if math.log(7/3)*r*c["shuntF"] > c["maxRiseS"]*(1+1e-12):
                    reasons.append("rise_lower_bound")
        elif mode.startswith("hold_"):
            cap, v = x+c["parallelF"], c["railV"]
            lines.append(f"C{i} {n} 0 {cap} IC={v}")
            if mode == "hold_current":
                lines.append(f"I{i} {n} 0 {c['currentA']}")
                t = .05*v*cap/c["currentA"]
            else:
                lines.append(f"R{i} {n} 0 {c['resistanceOhm']}")
                t = -math.log(.95)*cap*c["resistanceOhm"]
            y["hold_s"] = t
            durations.append(t)
            reads.append(f".meas tran hold_s{i} when v({n})={.95*v} fall=1")
            if cap < c.get("minTotalF", 0)*(1-1e-12):
                reasons.append("total_capacitance")
        else:
            r, cap = (x, c["shuntF"]) if mode == "rc_resistor" else (
                c["resistanceOhm"], x+c.get("parallelF", 0))
            lines += [f"V{i} {power} 0 1"]
            if mode == "highpass":
                lines += [f"C{i} {power} {n} {cap} IC=0", f"R{i} {n} 0 {r}"]
                edge = "0.3678794411714423 fall=1"
            else:
                lines += [f"R{i} {power} {n} {r}", f"C{i} {n} 0 {cap} IC=0"]
                edge = "0.6321205588285577 rise=1"
            y["tau_s"] = r*cap
            durations.append(r*cap)
            reads.append(f".meas tran tau_s{i} when v({n})={edge}")
        if direct:
            key, expr, value = direct
            y[key] = value
            reads.append(f".meas tran {key}{i} find {expr} at=MEASURE")
        rows.append(dict(value=x, analytic=y, violations=reasons))
    durations = durations or [1e-6]
    end = max(durations)
    lines.append(f".tran {min(durations)/200:.16e} {end*2:.16e} 0 {end/100:.16e} uic")
    lines += [s.replace("MEASURE", f"{end:.16e}") for s in reads]
    return ("\n".join(lines+[".end", ""])).encode("ascii"), rows


def evaluate(facts, parts, ref, p, role, values, folder):
    """Evaluate a single operating hypothesis. All candidate values must be SI."""
    out = dict(grounded=False, constrained=False, complete=False, allowed=[], runs=0,
               cacheHits=0, batches=0, results=[], condition={}, reason="unsupported")
    batch = dict(runs=0, cacheHits=0)
    try:
        kind = p["kind"]
        if (kind not in sc.ROLES or role not in sc.ROLES[kind] or not ref.startswith(kind)
                or not isinstance(values, list) or not 1 <= len(values) <= 12
                or not all(type(v) in (float, int) and sc.RANGE[kind][0] <= v <= sc.RANGE[kind][1]
                           for v in values)):
            out["reason"] = "bad_input_or_range"
            return out
        c = _condition(facts, parts, ref, p, role)
        if not c:
            out["reason"] = "insufficient_evidence"
            return out
        xs = list(dict.fromkeys(map(float, values)))
        out.update(grounded=True, condition=c, constrained=c["constrained"], count=len(xs))
        deck, rows = _deck(c, xs)
        keys = [k+str(i) for i, r in enumerate(rows) for k in r["analytic"]]
        raw = sc._measure(Path(folder), deck, keys, batch, out)
        for i, row in enumerate(rows):
            row["measured"] = {k: raw[k+str(i)] for k in row["analytic"]}
            if not all(math.isclose(row["measured"][k], v, rel_tol=.001)
                       for k, v in row["analytic"].items()):
                out["reason"] = "solver_disagreement"
                return out
            row["passed"] = not row["violations"]
        out.update(complete=True, allowed=[r["value"] for r in rows if r["passed"]],
                   results=rows, reason="constrained" if c["constrained"] else "response_only")
    except (OSError, subprocess.SubprocessError, ArithmeticError, ValueError, LookupError,
            TypeError, AttributeError) as exc:
        out["reason"] = "failed_" + type(exc).__name__
    finally:
        out.update(batches=batch["runs"], runs=batch["runs"]*out.get("count", 0),
                   cacheHits=batch["cacheHits"]*out.get("count", 0))
        if "simulator" in batch:
            out["simulator"] = batch["simulator"]
    return out
