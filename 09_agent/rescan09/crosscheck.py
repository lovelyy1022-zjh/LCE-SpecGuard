"""Require independent evidence for a synchronized marking change."""
from fractions import Fraction

from geo_rebuild import quantity, nominal
from nominal_engine import peers


def distance(a, b):
    return float(max(a / b, b / a)) if a and b else 1.


def shared(ref, part, neighbors, guess, votes, proposed, allowed, tests, role,
           primary, probe, declared):
    """Verdict on the installed part and entitlement to replace it are distinct.

    The two GPT inspections count as one evidence channel. Neither a typical
    value nor a library name by itself establishes an intentional setpoint.
    """
    kind = ref[0]
    q = quantity(part["sch"], kind)
    if not q or q != quantity(part["pcb"], kind):
        return dict(alarm=False, replace=False, hold=False, evidence=["not comparable"])
    fixed = quantity(nominal(kind, part["library"]), kind)
    twin, _, bank = peers(ref, part, neighbors)
    mirror = next(iter(twin)) if len(twin) == 1 else None
    outside = bool(guess and not guess["low"] <= q <= guess["high"])
    bound = any(t["complete"] and t["constrained"] for t in tests)
    hard = bound and q not in allowed
    installed = fixed == q
    device = bool(fixed and not installed)
    contrast = bool(mirror and mirror != q)
    gross = bool(outside and (q > 3 * guess["high"] or 3 * q < guess["low"]))
    two = primary and probe
    weight = set(votes.get(proposed, {}))
    consensus = {"estimate", "first"} <= weight
    supported = consensus or bool(weight & {"first", "estimate"} and
                                  weight & {"datasheet", "symmetric", "local", "peer"})
    gap = distance(q, proposed)
    # Library variants may be reused for a tuned divider. A small difference
    # without a violated limit or independent functional evidence stays advisory.
    device_alarm = device and (hard or (distance(q, fixed) >= 4 and
                              (declared or outside or primary or probe or contrast)) or
                              (outside and two and supported and fixed == proposed))
    symmetry = contrast and (outside or hard or (two and distance(q, mirror) >= 4))
    functional = bool(outside and (primary or probe) and
                      (gross or (two and (supported or gap >= 4))))
    model = bool(two and declared and (outside or gross))
    if installed and not hard:
        symmetry = functional = model = False
    alarm = bool(device_alarm or hard or symmetry or functional or model)
    evidence = [k for k, flag in {
        "library": device, "library agrees": installed, "twin": contrast,
        "limit": hard, "masked interval": outside, "gross": gross,
        "role range": declared, "initial": primary, "independent": probe,
        "nominal agreement": consensus, "parallel": bool(bank)
    }.items() if flag]
    replace = bool(alarm and proposed and proposed != q and proposed in allowed and
                   all(t["complete"] for t in tests) and (
                       (device_alarm and proposed == fixed) or
                       (symmetry and mirror == proposed and supported and (primary or probe)) or
                       (hard and "datasheet" in weight and supported and (primary or probe)) or
                       (two and gross and gap >= 8 and supported and
                        (not bank or "symmetric" in weight) and role != "unknown")))
    # Never promote an ambiguous assertion to an edit. A credible unresolved
    # conflict blocks the whole transaction, even if other sites were repaired.
    hold = bool((alarm and not replace) or
                (not alarm and not installed and two and (outside or contrast or declared)))
    return dict(alarm=alarm, replace=replace, hold=hold, evidence=evidence)


def diode_path(facts, part):
    nets = {net for net, _ in part["pads"].values()}
    for name, value, pins in facts["devices"]:
        if "LED" not in (name+" "+value).upper() and not {"A", "K"} <= {p for p, _ in pins}:
            continue
        for _, n in pins:
            if n in nets and n.upper() not in {"GND","VCC","VDD","VBUS","3V3","5V","3.3V"}:
                return True
    return False


def synthesize(ref, p, facts, info, proposals, choice, feasible, guess, second, strong):
    """Constrain unseen package instances by circuit function and two masked readings."""
    if not strong or not guess or not second:
        return None
    q = Fraction(str(guess["preferred"]))
    if not q or q not in feasible or not {"first","estimate"} <= set(proposals.get(q, {})):
        return None
    if not any(v == q and name == "first" and basis != "weak" and role == guess["role"]
               for v, role, basis, name in second):
        return None
    tags = proposals[q]
    if choice and choice != q or any("fixed" in w for v,w in proposals.items() if v!=q):
        return None
    role = guess["role"]
    diode = ref.startswith("R") and role == "led" and diode_path(facts,p)
    pinned = "datasheet" in tags or "symmetric" in tags
    nodes = {net for net, _ in p["pads"].values()}
    core = bool(ref.startswith("C") and role == "decoupling" and
                guess["basis"] == "device_function" and
                any(n.upper() in {"0V","GND","AGND","DGND"} for n in nodes) and
                any(net in nodes and pin.upper() in {"VDDCORE","VCAP","VREGOUT","VCORE"}
                    for _, _, pins in facts["devices"] for pin,net in pins))
    if diode or pinned or core or (role == info["mapped"] and role not in {"diagnostic","bulk"}
                            and guess["basis"] in {"symmetry","device_function"}):
        return q
    return None
