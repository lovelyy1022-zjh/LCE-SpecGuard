"""Joint schematic/PCB previews for a missing two-terminal passive.

This module has no access to a scorer, original, BOM, case identity or file system.
Only the caller can publish a preview. A projected return is always provisional.
"""
from collections import defaultdict
from fractions import Fraction
from math import dist, hypot, isfinite, radians, tan
import re
from xml.etree import ElementTree as ET

from single_inputs import analyze
import coupled
import device_limits as dl
import loose
import rebuild
import remnant
import thru
import vacancy
from geo_rebuild import alternatives, point, pose, quantity, templates, xy
from joint_scan import gate, marked
from reaudit import verify_delta


def _drawing(doc):
    # Count physical endpoints, not just the number of pinrefs in a net.
    # A wire can end opposite a fully occupied junction. Require its explicit
    # junction marker, the exact pin pitch and a separate PCB witness.
    free = remnant._terminals(doc)
    nodes = loose._nodes(doc)
    out = {p: row for p, row in free.items() if p in nodes}
    for net in doc["sch"].findall(".//nets/net"):
        name = net.get("name")
        for seg in net.findall("segment"):
            ends = {p for w in seg.findall("wire") for p in remnant._vertices(w)}
            for j in seg.findall("junction"):
                p = point(*xy(j))
                if p not in out and p in ends and nodes.get(p) == (name, "shared"):
                    out[p] = (name, seg, "occupied", p)
    return out


def _clear(doc, side, p, radius, net, obstacles):
    """Conservative outline window. Reject intersections with other copper.

    For a circular arc up to 180 degrees, the chord inflated by the sagitta
    bounds its distance from the segment. A remote bend cannot invalidate
    every window on the board. This is not a filled-zone connectivity test.
    """
    if any(dist(p, q) <= r + radius for q, r in obstacles):
        return False
    count = 0
    for signal in doc["brd"].findall(".//signals/signal"):
        same = signal.get("name") == net
        for shape in signal.findall("polygon"):
            if shape.get("layer") != side:
                continue
            inside = vacancy._polygon(p, shape, radius)
            if inside is None or (inside and (not same or shape.get("pour", "solid") != "solid")):
                return False
            count += int(inside)
        if same:
            continue
        for wire in signal.findall("wire"):
            if wire.get("layer") != side:
                continue
            a, b = remnant._vertices(wire)
            angle = abs(float(wire.get("curve", 0)))
            if not isfinite(angle) or angle > 180 or (angle and a == b):
                return False
            reach = radius + float(wire.get("width", 0))/2 + dist(a, b)/2*tan(radians(angle)/4)
            if vacancy._edge(p, a, b) <= reach:
                return False
    return count == 1


def _tails(doc, layers):
    tails = defaultdict(list)
    for sig in doc["brd"].findall(".//signals/signal"):
        n = sig.get("name")
        if vacancy.ground(n):
            continue
        for w in sig.findall("wire"):
            layer = w.get("layer")
            if layer not in layers or float(w.get("curve", 0)):
                continue
            points = remnant._vertices(w)
            for a, b in (points, points[::-1]):
                if a != b and (a[0] == b[0] or a[1] == b[1]) and layers[layer].get(a) == (n, 1, a):
                    tails[n].append((layer, a, b))
    return tails


def _project(doc, nets, links, pkg, tails, obstacles):
    ground = [j for j, n in enumerate(nets) if vacancy.ground(n)]
    if len(ground) != 1:
        return
    g, = ground
    s = 1-g
    pad, = [p for p in pkg.findall("smd") if p.get("name") == links[g][1]]
    radius = .12 + hypot(float(pad.get("dx")), float(pad.get("dy")))/2
    for side, a, b in tails.get(nets[s], ()):
        for turn in (0, 90, 180, 270):
            tr = ("M" if side == "16" else "") + "R" + str(turn)
            x, y = pose(links[s][3], {"rot": tr}, (0, 0))
            center = point(a[0]-x, a[1]-y)
            ret = pose(links[g][3], {"rot": tr}, center)
            if ((ret[0]-a[0])*(a[1]-b[1]) != (ret[1]-a[1])*(a[0]-b[0])
                    or (ret[0]-a[0])*(a[0]-b[0])+(ret[1]-a[1])*(a[1]-b[1]) <= 0):
                continue
            if _clear(doc, side, ret, radius, nets[g], obstacles):
                yield center, tr, (a, ret) if s == 0 else (ret, a), 1, True


def _witnesses(doc, layers, links, nets, pkg, tails, obstacles, project):
    found = False
    for side, table in layers.items():
        offsets = [(-p[3][0], p[3][1]) if side == "16" else p[3] for p in links]
        relevant = {pt: v for pt, v in table.items() if v[0] in nets}
        for center, tr, a, b in alternatives(relevant, offsets):
            if (a[0], b[0]) != nets or min(a[1], b[1]) != 1:
                continue
            if side == "16":
                tr = "MR" + str((-int(tr[1:])) % 360)
            found = True
            yield center, tr, (a[2], b[2]), int(a[1] == 1) + int(b[1] == 1), False
    if not found and project:
        yield from _project(doc, nets, links, pkg, tails, obstacles)


def _smd(doc, bad):
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return []
    packages, layers = remnant._routes(doc)
    leaves = {v[0] for table in layers.values() for v in table.values() if v[1] == 1}
    if not leaves:
        return []
    drawing = _drawing(doc)
    if len(drawing) < 2:
        return []
    tails = _tails(doc, layers)
    obstacles = list(vacancy._obstacles(doc, packages))
    obstacles.extend((xy(v), max(float(v.get("diameter", 0))/2, float(v.get("drill", 0))/2 + .15))
                     for tag in (".//signal/via", ".//plain/hole") for v in doc["brd"].findall(tag))
    elements = doc["brd"].findall(".//elements/element")
    instances = doc["sch"].findall(".//instances/instance")
    names = {e.get("name") for e in doc["sch"].findall(".//parts/part") + elements}
    options = defaultdict(list)
    for kind, part, inst, elem, links in templates(doc, packages):
        model = part.get("library"), part.get("deviceset"), part.get("device")
        family = (model[1] + " " + elem.get("package")).upper()
        if re.search("POL|TANT|ELECTRO|ELCO|THERM|TRIM|BATT|DIODE|CELEC|POT", family):
            continue
        pkgs = packages[elem.get("library"), elem.get("package")]
        if len(pkgs) != 1 or len(pkgs[0].findall("smd")) != 2:
            continue
        ref, basis = remnant._reference(kind, names)
        for center, rot, a, b in alternatives(drawing, [x[2] for x in links]):
            nets = a[0], b[0]
            tags = {a[2], b[2]}
            if (a[0] == b[0] or bad.intersection(nets) or not leaves.intersection(nets)
                    or not tags.intersection({"wire", "junction", "direct"})
                    or ("occupied" in tags and "wire" not in tags)
                    or any(dist(xy(i), center) < .15 for i in instances)):
                continue
            project = "wire" in tags and not tags.intersection({"occupied", "stub"})
            evidence = _witnesses(doc, layers, links, nets, pkgs[0], tails, obstacles, project)
            for t, tr, pads, count, plane in evidence:
                if (any(dist(t, xy(e)) < .3 for e in elements)
                        or any(dist(pt, q) <= radius for pt in pads for q, radius in obstacles)
                        or any(pose(link[3], {"rot": tr}, t) != pad for link, pad in zip(links, pads))):
                    continue
                # Collapse only identical endpoint-to-net assignments. The drawing
                # origin for an asymmetric symbol can still be conventional.
                ends = tuple(sorted((x[0], x[3], pt) for x, pt in zip((a, b), pads)))
                key = kind, model, ends, t, tr.startswith("M")
                logical = [(k, pad, x[0], x[1]) for (k, pad, *_), x in zip(links, (a, b))]
                options[key].append(dict(kind=kind, ref=ref, basis=basis, nets=nets, model=model,
                    part=part, inst=inst, element=elem, pkg=elem.get("package"), center=center,
                    rot=rot, t=t, tr=tr, links=logical, leaves=count, plane=plane, drilled=False,
                    shared="occupied" in tags, weak=bool(tags.intersection({"stub", "occupied"}))))
    results = []
    for group in options.values():
        polar = {p["rot"] for p in group}
        if len(group) > 1:
            # The same two pins and pads may be exchanged together on a
            # non-polar two-terminal device. Keep only a conventional drawing.
            representatives = [p for p in group if p["rot"] in ("R0", "R90")]
            if len(representatives) != 1 or len(polar) != len(group):
                continue
            candidate, = representatives
        else:
            candidate, = group
        candidate["inferredLayout"] = len({p["center"] for p in group}) > 1
        results.append(candidate)
    direct = [p for p in results if not p["plane"]]
    return direct or results


def _indicators(devices, parts, nets):
    for ds, _, pins in devices:
        if not re.match(r"^LED(?:$|[-_])", ds.upper()):
            continue
        high = dl._pin(pins, "A", "+")
        low = dl._pin(pins, "K", "C", "-")
        if not high or not low or high == low:
            continue
        if low in nets and vacancy.ground(next(iter(nets-{low}))):
            node, rail = low, high
        elif high in nets and vacancy.ground(low):
            node, rail = high, next(iter(nets-{high}))
        else:
            continue
        if (sum(n == node for _, _, bank in devices for _, n in bank) != 1
                or any(node in dl.wires(p) for p in parts.values())):
            continue
        volts = dl.power(rail)
        if not volts and any(dl._models(name, mark, r"MAX232[A-Z]*")
                             and dl._pin(bank, "VCC") == rail for name, mark, bank in devices):
            volts = 5
        if volts and 2.5 <= volts <= 12:
            # Counterfactual 2 V LED, nominal 10 mA and dimmer 5/2 mA.
            # The drive and forward voltage are unknown, so these are previews.
            e12 = [v*m for m in (1, 10, 100) for v in (10,12,15,18,22,27,33,39,47,56,68,82)]
            yield tuple(next(q for q in e12 if q*ma >= (volts-2)*1000) for ma in (10,5,2))


def _soft_usb(devices, parts, nets):
    # Require a low-speed software USB path through two matched series
    # resistors to distinct GPIOs, two clamps and an isolated rail bias.
    for ds, _, pins in devices:
        if "USB" not in ds.upper():
            continue
        power, ground = dl._pin(pins, "VBUS"), dl._pin(pins, "GND")
        legs = dl._pin(pins, "D-"), dl._pin(pins, "D+")
        if (None in legs or not ground or not power or len({*legs, ground, power}) != 4
                or dl.power(power) != 5 or not vacancy.ground(ground) or nets != {power, legs[0]}):
            continue
        routes = []
        for leg in legs:
            rows = [p for p in parts.values() if p["kind"] == "R" and leg in dl.wires(p)]
            if (len(rows) != 1 or not dl.value(rows[0]) or not 10 <= dl.value(rows[0]) <= 100
                    or not any("ZENER" in name.upper() and dl._pin(t, "A") == ground
                               and dl._pin(t, "K", "C") == leg for name, _, t in devices)):
                break
            routes.append((next(iter(dl.wires(rows[0])-{leg})), dl.value(rows[0])))
        if len(routes) != 2 or routes[0][0] == routes[1][0] or routes[0][1] != routes[1][1]:
            continue
        if any(name.upper().startswith(("ATTINY", "ATMEGA")) and dl._pin(t, "GND") == ground
               and dl._pin(t, "VCC") == power and
               {r[0] for r in routes} <= {n for k, n in t if re.match(r"^P[A-Z]\d", k)}
               for name, _, t in devices):
            return True
    return False


def _assumptions(facts, parts, slot):
    nets = set(slot["nets"])
    devices = facts["devices"]
    if slot["kind"] == "R":
        if not any(p["kind"] == "R" and dl.wires(p) == nets for p in parts.values()):
            if any(dl._models(name, mark, "LTC4150[A-Z]*")
                   and {dl._pin(t,"SENSE+"), dl._pin(t,"SENSE-")} == nets
                   and dl._pin(t,"VDD") == dl._pin(t,"SENSE+") for name, mark, t in devices):
                # Full-scale +/-50 mV. The maximum current is not in the XML.
                yield "current sense", tuple(.05/a for a in (1,.5,2))
            if _soft_usb(devices, parts, nets):
                yield "clamped low-speed bus", (1500, 2200)
        for choices in _indicators(devices, parts, nets):
            yield "indicator", choices
    elif any(vacancy.ground(n) for n in nets):
        if any(dl._pin(t, "GND", "VSS") in nets and dl._pin(t, "VCC", "VDD") in nets
               and dl._pin(t, "GND", "VSS") != dl._pin(t, "VCC", "VDD") and len(t) >= 3
               for _, _, t in devices):
            yield "supply bypass", (100000, 1000000, 4700000)


def _votes(slot, prior):
    # Never bind a guessed model answer via a temporary or unrelated designator.
    if slot.get("basis") not in ("first", "interior", "tail"):
        return set()
    votes = set()
    for row in prior.get("trials", ()):
        if row.get("ref") != slot["ref"] or row.get("missing") is not True:
            continue
        for v in row.get("votes", ()):
            source = set(v.get("evidence", ()))
            n = v.get("si")
            if ("estimate" in source and source & {"first", "role"}
                    and type(n) in (int, float) and isfinite(n) and n > 0):
                q = n * (1 if slot["kind"] == "R" else 1e12)
                if q <= 1e12:
                    votes.add(float("%.11g" % q))
    return votes


def _domain(facts, parts, slot, prior):
    kind, ref = slot["kind"], slot["ref"] or slot["kind"]+"?"
    rows = dl.rules(facts, parts, ref, kind, slot["nets"])
    hard = {r["nominal"] for r in rows if r.get("supported") and r.get("nominal")}
    if len(hard) > 1:
        return None
    estimates = _votes(slot, prior)
    # Only topology and surviving components enter the inverse constraints.
    row = coupled.circuit_pair.empty(facts, parts, slot, {"wide": {}, "trials": []})
    window = row["window"]
    def feasible(q):
        return (0 < q <= 1e12 and coupled.circuit_pair.parameter.fits(q, window)
                and not any(r["violation"] or r.get("conditional")
                            for r in dl.rules(facts, parts, ref, kind, slot["nets"], q)))
    if hard:
        q, = hard
        if feasible(q):
            return q, "prescribed nominal", (q,), not estimates-hard
        return None
    suggestions = {x["q"] for x in row["domain"] if x["feasible"] and x["witnessed"]}
    for item in thru._extra(facts, parts, slot):
        q = item.get("recommendation") or item.get("hypothesis")
        if q and feasible(q):
            suggestions.add(q)
    if len(suggestions) > 1:
        return None
    roles = set(_assumptions(facts, parts, slot))
    if len(roles) > 1 and not suggestions:
        return None
    if suggestions:
        reason, domain = "pin or peer hypothesis", tuple(suggestions)
    elif roles:
        (reason, domain), = roles
    elif len(estimates) == 1 and not slot.get("plane"):
        reason, domain = "masked estimate", tuple(estimates)
    else:
        return None
    choices = tuple(dict.fromkeys(float(q) for q in domain if feasible(q)))
    agreed = set(choices) & estimates
    if not choices or len(agreed) > 1:
        return None
    return next(iter(agreed), choices[0]), reason, choices, False


_INVALID = (ValueError, LookupError, TypeError, ArithmeticError, AttributeError, StopIteration,
            RuntimeError, ET.ParseError)


def _options(doc):
    bad = dl.disputed(doc)
    options = _smd(doc, bad)
    direct = {(s["t"], s["tr"].startswith("M"), frozenset(s["nets"]))
              for s in options if not s["weak"]}
    options = [s for s in options if not s["weak"] or
               (s["t"], s["tr"].startswith("M"), frozenset(s["nets"])) not in direct]
    options.extend(dict(s, plane=False, drilled=True, weak=not s["aligned"], shared=False)
                   for s in thru._candidates(doc) if s["leaves"] and not bad.intersection(s["nets"]))
    return options


def _outline_inverse(before, after, ops):
    # This case has no second wire to verify. Recover the exact *pre-insertion*
    # state, validate its other operations, then replay only the documented
    # addition. The fresh projection must produce the entire submitted byte pair.
    if verify_delta(before, after, ops):
        return False
    changes, added = coupled.cycle.changes(after, ops)
    if not added or not re.fullmatch(r"[RC]\d+", added):
        return False
    prefix = before
    if changes:
        prefix = gate.assemble(analyze(before)[2], changes, None)
        if not coupled.valid(before, prefix, list(changes)):
            return False
    doc = analyze(prefix)[2]
    slot, = _options(doc)
    if not slot["plane"] or slot["kind"] != added[0] or added != rebuild._ref(doc, added[0]):
        return False
    part = analyze(after)[1][added]
    q = quantity(part["sch"], added[0])
    if not q or part["pcb"] != part["sch"]:
        return False
    regenerated = gate.assemble(doc, {}, dict(slot, ref=added, value=marked(q, added[0])))
    return regenerated == after


def valid(before, after, ops):
    """Validate the addition, the other changes and unselected objects, never authorization."""
    try:
        if not ops or sum(k.startswith("lost:") for k in ops) > 1:
            return False
        if coupled.valid(before, after, ops):
            return True
        return any(k.startswith("lost:") for k in ops) and _outline_inverse(before, after, ops)
    except _INVALID:
        return False


def _reject(reason, count=0):
    return None, dict(ref="", reason=reason, unique=False, candidateCount=count)


def _propose(state, prior):
    facts, parts, doc = analyze(state)
    candidates = _options(doc)
    if len(candidates) != 1:
        return _reject("ambiguous geometry" if candidates else "no paired vacancy", len(candidates))
    slot, = candidates
    kind = slot["kind"]
    if any(rebuild.clue(kind, text) for text in (*slot["model"], slot["pkg"])):
        return _reject("embedded value conflicts with blind inference")
    ref = rebuild._ref(doc, kind)
    if not ref:
        return _reject("no free designator")
    choice = _domain(facts, parts, slot, prior)
    if not choice:
        return _reject("no defensible nominal hypothesis")
    q, reason, domain, hard = choice
    amount = Fraction(str(q))
    mark = marked(amount, kind)
    if quantity(mark, kind) != amount:
        return _reject("precision loss")
    edited = gate.assemble(doc, {}, dict(slot, ref=ref, value=mark))
    if not valid(state, edited, ["lost:"+ref]):
        return _reject("inverse mismatch")
    added = analyze(edited)[1][ref]
    if not dl.joined(added) or dl.wires(added) != set(slot["nets"]) or dl.value(added) != q:
        return _reject("pin or value mismatch")
    recheck = [r for r in dl.scan(edited) if r["ref"] == ref]
    if any(r["violation"] or r.get("conditional") for r in recheck):
        return _reject("operating condition")
    unique = (hard and not slot["plane"] and slot["leaves"] == 2 and not slot["weak"]
              and not slot["inferredLayout"] and len(recheck) == 1
              and recheck[0]["supported"] and recheck[0].get("nominal") == q)
    info = dict(ref=ref, q=float(q), unique=bool(unique), reason=reason,
                candidateCount=len(domain), alternatives=list(domain),
                returnOutline=slot["plane"], drilled=slot["drilled"], inverse=True,
                sharedJunction=slot["shared"], freeEnds=slot["leaves"],
                conventionalOrigin=slot["inferredLayout"])
    if slot["basis"] in ("first", "interior") and slot["ref"]:
        info["claim"] = "lost:" + slot["ref"]
    return edited, info


def propose(state, prior):
    """Return a materialized copy and public evidence, without writing the input."""
    try:
        return _propose(state, prior or {})
    except _INVALID:
        return _reject("unsupported geometry or evidence")
