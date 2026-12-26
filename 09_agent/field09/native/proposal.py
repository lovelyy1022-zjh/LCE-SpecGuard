"""Generate opaque proposals using only a damaged editor snapshot, never the fixture."""
from hashlib import sha256
from itertools import combinations
import json
from math import dist, isfinite


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode()).hexdigest()


def points(line):
    return [(line[t + "X"], line[t + "Y"]) for t in ("start", "end")]


def endpoint(line, pcb):
    """Infer the one free endpoint from same-net adjacent terminals, traces and vias."""
    nearby = [(p["x"], p["y"]) for p in pcb["pads"] + pcb["vias"]
              if p["net"] == line["net"] and p.get("layer") in (None, 12, line["layer"])]
    nearby += [point for r in pcb["lines"] if r != line and r["net"] == line["net"]
               and r["layer"] == line["layer"] for point in points(r)]
    ends = points(line)
    free = [p for p in ends if all(dist(p, q) > 1 for q in nearby)]
    if len(free) == 1:
        return free[0], ends[1 - ends.index(free[0])]
    return None


def facing(a, b):
    (p, u), (q, v) = a, b
    for axis in (0, 1):
        if len({t[1-axis] for t in (u, p, q, v)}) == 1:
            return u[axis] < p[axis] < q[axis] < v[axis] or v[axis] < q[axis] < p[axis] < u[axis]
    return False


def open_tracks(state):
    drc = state["drc"]["detailed"]
    check(drc["totalCount"] == len(drc["violations"]), "incomplete DRC")
    return sorted({v["obj1"] for v in drc["violations"]
                   if v["obj1Type"] == "Track" and v["errorType"] == "No Connection"})


def _catalog(state):
    pcb = state["pcb"]
    lines = {line["primitiveId"]: line for line in pcb["lines"]}
    check(len(lines) == len(pcb["lines"]), "duplicate primitive")
    ids = open_tracks(state)
    check(2 <= len(ids) <= 12 and not len(ids) % 2, "unsupported open count")
    check(all(i in lines for i in ids), "orphan DRC")
    snap = digest([ids, lines, sorted(pcb["pads"], key=digest), sorted(pcb["vias"], key=digest)])
    rows, allowed = [], {}
    ends = {i: endpoint(lines[i], pcb) for i in ids}
    for i, j in combinations(ids, 2):
        a, b = lines[i], lines[j]
        pair = [ends[i], ends[j]]
        ok = all(pair)
        gap = dist(pair[0][0], pair[1][0]) if ok else None
        key = digest([snap, i, j])[:16]
        width = a["lineWidth"] if a["lineWidth"] == b["lineWidth"] else None
        row = dict(id=key, sameNet=bool(a["net"] and a["net"] == b["net"]),
                   sameLayer=a["layer"] == b["layer"], sameWidth=width is not None,
                   freeEnds=ok, collinear=ok and facing(*pair), gapMil=round(gap, 3) if ok else None,
                   widthMil=width, drcTracks=2)
        rows.append(row)
        if (row["sameNet"] and row["sameLayer"] and row["collinear"]
                and width and isfinite(width) and 0 < width <= 100 and a["layer"] in (1, 2)
                and max(10, width) <= gap <= 1000):
            allowed[key] = dict(anchors=[a, b], ends=[p[0] for p in pair],
                                net=a["net"], layer=a["layer"], lineWidth=width)
    check(len({r["id"] for r in rows}) == len(rows), "candidate collision")
    return dict(snapshot=snap, openTracks=len(ids), candidates=sorted(rows, key=lambda r:r["id"])), allowed


def prepare(state):
    """Only this object is intended to be shared with a candidate selector."""
    return _catalog(state)[0]


def resolve(state, proposal):
    """Reject model-supplied geometry, partial plans, ambiguous anchors and stale snapshots."""
    card, valid = _catalog(state)
    check(type(proposal) is dict and set(proposal) == {"snapshot", "actions"}, "proposal schema")
    check(proposal["snapshot"] == card["snapshot"], "stale snapshot")
    actions = proposal["actions"]
    check(type(actions) is list, "actions schema")
    if not actions:
        return []
    check(len(actions) * 2 == card["openTracks"], "partial plan")
    keys = []
    for action in actions:
        check(type(action) is dict and set(action) == {"op", "candidate"}
              and action["op"] == "bridge_gap" and type(action["candidate"]) is str,
              "action schema")
        keys.append(action["candidate"])
    check(len(set(keys)) == len(keys) and set(keys) == set(valid), "inadmissible or ambiguous")
    plan = [valid[key] for key in sorted(keys)]
    used = sorted(a["primitiveId"] for sol in plan for a in sol["anchors"])
    check(used == open_tracks(state), "overlap or uncovered open")
    return plan


def reference(state):
    """Explicit development control. The selector sees no injection metadata."""
    card, valid = _catalog(state)
    p = dict(snapshot=card["snapshot"],
             actions=[dict(op="bridge_gap", candidate=k) for k in sorted(valid)])
    check(resolve(state, p), "no plan")
    return p
