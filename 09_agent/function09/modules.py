"""Infer motifs from pins and nets, then test bounded alternatives with ngspice."""
import re
import sys
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "recover09"))
from recover import rail, number, transient, check
from simulator import simulate, run_deck


def role(kind, nets, info):
    if len(set(nets)) != 2:
        return "unknown"
    voltage = [rail(n) for n in nets]
    positive = any(voltage)
    ground = 0 in voltage
    signals = [n for n in nets if rail(n) is None]
    adjacent = [(r, x) for r, x in info.items() if set(signals).intersection(x["nodes"])]
    pins = {pin.upper() for _, x in adjacent for group in x["groups"]
            for pin, n in group.items() if n in signals}
    if kind == "C":
        if positive and ground:
            return "bypass"
        if ground and any(x["kind"] == "R" for _, x in adjacent):
            return "RC shunt"
        return "coupling" if not ground and not positive else "shunt"
    if any(r.startswith(("LED", "D")) and "LED" in (r+x["device"]+x["pkg"]).upper()
           for r, x in adjacent):
        return "indicator"
    if pins.intersection({"FB", "ADJ", "VFB", "FEEDBACK"}):
        return "feedback"
    if positive and signals:
        return "bus pull" if any(re.search("SDA|SCL", s) for s in pins.union(signals)) else "pull-up"
    if ground and signals:
        return "pull-down"
    if len(signals) == 2:
        if any(re.search("SDA|SCL", n) for n in signals):
            if any("NC_TRACE" in x["pkg"] and any(rail(n) for n in x["nodes"]) for _, x in adjacent):
                return "bus pull"
        return "series"
    return "unknown"


def classify(info):
    return {r: role(x["kind"], x["nodes"], info) for r, x in info.items()
            if x["kind"] and len(x["nodes"]) == 2}


@lru_cache(maxsize=1024)
def led_current(volts, resistance):
    check(1.2 <= volts <= 6 and 1 <= resistance <= 1e10, "indicator range")
    lines = ["Indicator test", f"V1 v 0 {volts}", f"R1 v a {resistance:.12g}",
             "D1 a 0 led", ".model led d(is=1e-18 n=2 rs=12)", ".tran 10n 1u",
             ".meas tran current find i(V1) at=.5u", ".end"]
    return round(-1000 * run_deck(lines, ["current"])["current"], 6)


def compare(kind, nets, info, values):
    # Test the absent branch against a local stimulus. A pass cannot identify a BOM value.
    family = role(kind, nets, info)
    v = next((rail(n) for n in nets if rail(n)), 3.3)
    if not 1.2 <= v <= 6:
        return dict(role=family, trials=[], supported=False)
    options = set(values)
    if family == "bypass":
        options.update(["10nF", "0.1uF", "1uF", "10uF"])
        others = tuple(sorted(number(x["value"]) for x in info.values()
                       if x["kind"] == "C" and set(x["nodes"]) == set(nets)))
        def probe(value):
            caps = others + ((value,) if value else ())
            return max(transient(tuple(sorted(caps)), 20, ns) for ns in (100, 800))
        unit = "max_mV"
        def passes(y, absent):
            return y < absent and y <= 50
    elif family in ("bus pull", "pull-up", "pull-down"):
        options.update(["100", "1000", "2200", "4700", "10000", "1000000"])
        # Pull-down is tested with mirrored logic. The driver is a stimulus.
        def probe(value):
            x = simulate(v, value or 1e10, 100e-12)
            return [round(x[k], 6) for k in ("high", "low", "recover", "supply")]
        unit = "high_V,low_V,recovery_V,current_A"
        def passes(y, absent):
            return min(y[0], y[2]) >= .7*v and y[1] <= .3*v and abs(y[3]) <= .005 and y[2] > absent[2]
    elif family == "indicator":
        options.update(["33", "330", "1000", "4700", "1000000"])
        def probe(value):
            return led_current(v, value or 1e10)
        unit = "indicator_mA"
        def passes(y, absent):
            return .15 <= y <= 12 and y > absent
    else:
        return dict(role=family, trials=[], supported=False)
    absent = probe(None)
    trials = []
    for value in sorted({number(s) for s in options}):
        if not (1 <= value <= 1e10 if kind == "R" else 1e-14 <= value <= .01):
            continue
        y = probe(value)
        trials.append(dict(value=value, response=y, passed=passes(y, absent)))
    return dict(role=family, unit=unit, open=absent, trials=trials, supported=True)
