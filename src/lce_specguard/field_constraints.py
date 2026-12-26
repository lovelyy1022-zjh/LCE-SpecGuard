"""Model-independent checks on grouped, inferred passive constraints.

Ohms and pF are the interchange units. Test slopes are diagnostic 1 V
conductance and stored charge, never inferred operating conditions.
"""
from collections import Counter
from decimal import Decimal
from fractions import Fraction
import re

from .branch_checks import check_branch


def quantity(text, kind):
    """Parse unambiguous passive markings. Unsupported text is not a zero."""
    if kind not in ("R", "C") or not isinstance(text, str) or len(text) > 48:
        return None
    t = text.strip().replace("µ","u").replace("μ","u").replace("Ω","ohm")
    t = re.sub(r"\s+", "", t)
    if kind == "R":
        t = re.sub(r"(?i)ohms?$", "", t)
        scale = {"":1, "R":1, "r":1, "k":1000, "K":1000, "M":10**6, "m":Fraction(1,1000)}
    else:
        # Unmarked capacitances have no reliable unit in an EDA value field.
        if t.endswith(("f","F")):
            t = t[:-1]
        elif t.isnumeric():
            return None
        scale = {"p":1, "P":1, "n":1000, "N":1000, "u":10**6, "U":10**6, "m":10**9}
    match = re.fullmatch(r"(\d+(?:\.\d*)?|\.\d+)([a-zA-Z]?)(\d*)", t)
    if not match or match[2] not in scale or (match[3] and ("." in match[1] or not match[2])):
        return None
    number = match[1] + (("." + match[3]) if match[3] else "")
    return Fraction(number) * scale[match[2]]


def decimal(q):
    return format(Decimal(q.numerator) / Decimal(q.denominator), "f")


def exercise(kind, value, nets):
    """Check a unit stimulus independently from the model's proposed range."""
    if len(nets) != 2 or len(set(nets)) != 2 or not all(nets) or value is None or value <= 0:
        return None
    if kind == "R":
        args = dict(kind="series", supply="1 V", unit="A", nodes=nets)
        obs = dict(id="probe", resistance=decimal(value)+" ohm", connections={"R": nets})
    else:
        # 1 ohm test impedance. At 1 V, the numerical value in seconds also
        # equals the charge in coulombs. This is not the application's time constant.
        if "__stimulus__" in nets:
            return None
        nodes = ["__stimulus__", *nets]
        args = dict(kind="rc", capacitor=decimal(value)+" pF", unit="s", nodes=nodes)
        obs = dict(id="probe", resistance="1 ohm", connections={"R": nodes[:2], "capacitor": nets})
    row = check_branch(dict(args, range=["0", "1000000000000"]), obs)
    if row["pass"] is not True:
        return None
    return {("A_at_1V" if kind=="R" else "s_at_1ohm"):row["value"]}


def verify_constraints(parts, groups):
    """Check only measurable inferences. Preserve uncovered and conflicting rows."""
    assigned = Counter(ref for g in groups for ref in g["refs"])
    report = {}
    for ref, p in parts.items():
        q = quantity(p["sch"], p["kind"])
        pcb = quantity(p["pcb"], p["kind"])
        pads = p["pads"]
        intact = (len(pads)==2 and all(net and actual==[net] for net,actual in pads.values())
                  and not p.get("ambiguous"))
        nets = [net for net,_ in pads.values()]
        probe = exercise(p["kind"], q, nets) if intact else None
        row = report[ref] = dict(state="unknown", test=probe, agrees=q is not None and pcb==q,
                                 connected=intact, role=None)
        if assigned[ref] != 1:
            continue
        g = next(g for g in groups if ref in g["refs"])
        row["role"] = g["role"]
        if g["role"]=="unknown" or g["unit"]!=("ohm" if p["kind"]=="R" else "pF"):
            continue
        try:
            a,b = (Fraction(str(g[k])) for k in ("min","max"))
        except (ArithmeticError,ValueError):
            continue
        if not (0 <= a < b <= 10**15) or q is None or pcb is None:
            continue
        row["range"] = [str(a),str(b)]
        if intact and (probe or q==0):
            row["state"] = "inside" if a <= q <= b and a <= pcb <= b else "outside"
    return report
