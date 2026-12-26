"""Read-only cross-domain vacancy audit. No access to proposals, prior designs or scores."""
from collections import Counter, defaultdict
import math
from pathlib import Path
import re
import sys

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / "reblind09")]
from geo_rebuild import anchors, alternatives, nominal, templates, ref_for, point, pose, xy


def _vertices(wire):
    return [point(float(wire.get("x"+i)), float(wire.get("y"+i))) for i in "12"]


def _terminals(doc):
    # Count the *physical* incidence of each segment at a dot. A surviving
    # sibling pin is a possible attachment, not proof that the dot is complete.
    pins = anchors.pin_positions(anchors.electrical_data(doc))
    occupied = set(pins.values())
    ends = defaultdict(list)
    for net in doc["sch"].findall(".//nets/net"):
        for seg in net.findall("segment"):
            wires = Counter(p for w in seg.findall("wire") for p in _vertices(w))
            attached = Counter(pins[anchors.identity(t)] for t in seg.findall("pinref")
                               if anchors.identity(t) in pins)
            labels = {point(*xy(t)) for t in seg.findall("label")}
            dots = {point(*xy(t)) for t in seg.findall("junction")}
            for p in wires.keys() | attached.keys():
                contacts = wires[p] + attached[p]
                if p in dots and contacts < 3 and (wires[p] or contacts == 1):
                    tag = "junction"
                elif contacts == 1 and wires[p] and p not in occupied:
                    tag = "stub" if p in labels or seg.find("label") is not None else "wire"
                elif contacts == 1 and not wires and not labels and len(seg.findall("pinref")) == 1:
                    tag = "direct"
                else:
                    continue
                ends[p].append((net.get("name"), seg, tag, p))
    return {p: row[0] for p, row in ends.items() if len(row) == 1}


def _routes(doc):
    # Ignore contactref records here. Losing one record never frees a physical pad.
    packages = defaultdict(list)
    for lib in doc["brd"].findall(".//board/libraries/library"):
        for pkg in lib.findall("./packages/package"):
            packages[lib.get("name"), pkg.get("name")].append(pkg)
    taken = set()
    for el in doc["brd"].findall(".//elements/element"):
        for pkg in packages[el.get("library"), el.get("package")]:
            taken.update(pose(xy(pad), el, xy(el)) for pad in pkg if pad.tag in ("smd", "pad"))
    degree = defaultdict(Counter)
    for sig in doc["brd"].findall(".//signals/signal"):
        taken.update(point(*xy(v)) for v in sig.findall("via"))
        for wire in sig.findall("wire"):
            layer = wire.get("layer")
            if layer in ("1", "16"):
                for pt in _vertices(wire):
                    degree[layer, pt][sig.get("name")] += 1
    layers = defaultdict(dict)
    for (layer, pt), counts in degree.items():
        if len(counts) == 1 and pt not in taken:
            net, n = next(iter(counts.items()))
            layers[layer][pt] = net, n, pt
    return packages, layers


def _reference(kind, names):
    ref, basis = ref_for(kind, names)
    if basis == "temporary" and not any(re.fullmatch(kind+r"[1-9]\d*", n) for n in names):
        return kind+"1", "first"
    return ref, basis


def _inspect(doc):
    if len(doc["sch"].findall(".//sheets/sheet")) != 1:
        return [], []
    left = _terminals(doc)
    if len(left) < 2:
        return [], []
    packages, layers = _routes(doc)
    instances = doc["sch"].findall(".//instances/instance")
    elements = doc["brd"].findall(".//elements/element")
    names = {p.get("name") for p in doc["sch"].findall(".//parts/part")+elements}
    styles = Counter((e.get("part", "")[:1], e.get("rot", "R0")) for e in instances)
    seen = Counter(p[0] for layer in layers.values() for p in layer.values() if p[1] == 1)
    claims, options = {}, {}
    for kind, part, inst, elem, links in templates(doc, packages):
        ref, basis = _reference(kind, names)
        model = part.get("library"), part.get("deviceset"), part.get("device")
        for s, sr, a, b in alternatives(left, [x[2] for x in links]):
            if a[0] == b[0] or any(math.dist(xy(i), s) < .15 for i in instances):
                continue
            nets = a[0], b[0]
            tags = [a[2], b[2]]
            labels_only = tags == ["stub", "stub"]
            addr = tuple(sorted((a[3], b[3])))
            identity = addr, kind
            strength = sum(tag != "stub" for tag in tags)
            sign = ("junction" in tags or "wire" in tags)
            # A missing plane return can leave only one route. Do not synthesize
            # the location of that pad from an outline or from a numbering hole.
            if strength == 2 and sign and (any(seen[n] for n in nets) or "wire" in tags):
                evidence = sorted(tags) + (["shared route leaf"] if any(seen[n] for n in nets) else [])
                claims.setdefault(identity, (1, ref, basis, sorted(nets), evidence, None))
            elif basis == "interior" and "stub" in tags and not labels_only:
                # A labelled bus branch may share a node with an existing IC.
                # Require a numbering hole and a different net at the exact
                # symbol pitch. No location of a PCB land is implied.
                if "wire" in tags or "direct" in tags:
                    claims.setdefault(identity, (1, ref, basis, sorted(nets),
                                                  sorted(tags)+["unique gap"], None))
            for layer, pads in layers.items():
                offsets = [(-x[3][0], x[3][1]) if layer == "16" else x[3] for x in links]
                for t, tr, c, d in alternatives(pads, offsets):
                    if (c[0], d[0]) != nets or any(math.dist(xy(i), t) < .3 for i in elements):
                        continue
                    leaves = int(c[1] == 1) + int(d[1] == 1)
                    if labels_only and leaves < 2:
                        continue
                    if not leaves and (strength < 2 or not sign):
                        continue
                    if layer == "16":
                        tr = "MR"+str((-int(tr[1:])) % 360)
                    if any(pose(link[3], {"rot": tr}, t) != pad[2]
                           for link, pad in zip(links, (c, d))):
                        continue
                    paired = dict(sch=s, brd=t, rot=sr, tr=tr, pkg=elem.get("package"), layer=layer)
                    evidence = sorted(tags) + ["matched net pair", "pad pitch", f"{leaves} route leaves"]
                    priority = 2 + leaves
                    if identity not in claims or claims[identity][0] < priority:
                        claims[identity] = (priority, ref, basis, sorted(nets), evidence, paired)
                    # Preserve segment objects for geo_rebuild.insert. Multiple
                    # possible library variants stay separate for the caller.
                    anchors_ = [(k, pad, net, seg) for (k, pad, *_), (net, seg, *_) in zip(links, (a, b))]
                    score = (strength, leaves, int(kind == "C" and sr in ("R0", "R90")), styles[kind, sr])
                    key = identity, layer, t, model
                    if key not in options or options[key]["score"] < score:
                        options[key] = dict(kind=kind, ref=ref, basis=basis, nets=nets, pkg=elem.get("package"),
                            part=part, inst=inst, element=elem, center=s, rot=sr, links=anchors_,
                            t=t, tr=tr, model=model, fixed=nominal(kind, model[1]), score=score)
    result = []
    for addr in sorted({k[0] for k in claims}):
        contenders = [v for k, v in claims.items() if k[0] == addr]
        best = max(row[0] for row in contenders)
        choices = [r for r in contenders if r[0] == best]
        rank, ref, basis, nets, evidence, slot = choices[0]
        if len(choices) > 1:
            ref, basis, slot = "", "ambiguous", None
        elif basis == "temporary":
            ref = ""
        alarm = bool(ref and (rank >= 2 or "shared route leaf" in evidence or "unique gap" in evidence or
                              ("direct" in evidence and "wire" in evidence)))
        result.append(dict(ref=ref, basis=basis, alarm=alarm, block=True,
                           evidence=evidence, nets=nets, slot=slot))
    return result, list(options.values())


def scan(pair):
    """Return JSON-compatible findings; blocked findings need review even without a ref."""
    return _inspect(anchors.parse_pair(pair))[0]


def slots(doc):
    """Return paired physical candidates only. Resolve competing layouts before insertion."""
    return _inspect(doc)[1]
