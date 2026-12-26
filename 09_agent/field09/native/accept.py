"""Acceptance checks. Only this stage can see the fixture's clean baseline."""
from collections import Counter
from pathlib import Path
import sys

from proposal import check, open_tracks

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "net09" / "native"))
from grade_matrix import canon, copper, drift, line


def protect(a, b):
    for key in ("components", "pads", "vias", "outline"):
        check(canon(a["pcb"][key]) == canon(b["pcb"][key]), "board changed " + key)
    check(Counter(a["pcb"]["netNames"]) == Counter(b["pcb"]["netNames"]), "net names changed")
    check(a["pcb"]["counts"]["arcs"] == b["pcb"]["counts"]["arcs"], "arc count")
    for key in ("components", "wires", "netFlags", "netLabels"):
        check(canon(a["sch"][key]) == canon(b["sch"][key]), "schematic changed " + key)
    check(canon(a["sch"]["netlist"]["nets"]) == canon(b["sch"]["netlist"]["nets"]), "netlist")
    check(canon(a["pours"]) == canon(b["pours"]), "pour object drift")
    check(a["erc"]["totalCount"] == b["erc"]["totalCount"]
          and canon(a["erc"]["violations"]) == canon(b["erc"]["violations"]), "ERC changed")


def report(state):
    return state["drc"]["detailed"]


def exact(a, b):
    protect(a, b)
    check(not drift(a["pcb"]["lines"], b["pcb"]["lines"], []), "trace drift")
    # Saving quantizes newly created endpoints to 0.0001 mil. Only DRC markers
    # attached to open tracks may move with the corresponding midpoint.
    def violations(s):
        return canon([{k: x for k, x in v.items() if k != "position" or
                       v["errorType"] != "No Connection" or v["obj1Type"] != "Track"}
                      for v in report(s)["violations"]])
    check(violations(a) == violations(b)
          and report(a)["totalCount"] == report(b)["totalCount"], "DRC drift")


def injected(obs, broken):
    a = obs["baseline"]
    protect(a, broken)
    exact(obs["broken"], broken)
    check(len(obs["choice"]) == 2 and not open_tracks(a), "unsupported fixture")
    check(len(open_tracks(broken)) == 4 and report(broken)["totalCount"] == report(a)["totalCount"] + 4,
          "missing native open evidence")
    rest = [v for v in report(broken)["violations"]
            if v["errorType"] != "No Connection" or v["obj1Type"] != "Track"]
    check(canon(report(a)["violations"]) == canon(rest), "unexpected defects")
    normal = [x for x in a["pcb"]["lines"] if x not in obs["choice"]]
    untouched = [x for x in broken["pcb"]["lines"] if x["primitiveId"] not in open_tracks(broken)]
    check(canon(normal) == canon(untouched), "unselected injection drift")
    check(copper(a["pcb"]["lines"]) != copper(broken["pcb"]["lines"]), "no copper delta")


def partial_verified(broken, plan, edited, reopened):
    """Validate the single successful native write in the rollback challenge."""
    protect(broken, reopened)
    exact(edited["repaired"], reopened)
    first, missing = plan
    check(open_tracks(reopened) == sorted(x["primitiveId"] for x in missing["anchors"]),
          "unexpected residual open")
    check(report(reopened)["totalCount"] == report(broken)["totalCount"] - 2, "DRC delta")
    a, b = first["ends"]
    bridge = dict(primitiveId="expected bridge", net=first["net"], layer=first["layer"],
                  lineWidth=first["lineWidth"], startX=a[0], startY=a[1], endX=b[0], endY=b[1])
    expected = broken["pcb"]["lines"] + [bridge]
    check(not drift(expected, reopened["pcb"]["lines"], first["anchors"] + [bridge]),
          "negative control changed unselected objects")


def grade(obs, broken, edited, reopened):
    baseline = obs["baseline"]
    injected(obs, broken)
    states = [baseline, broken, edited["repaired"], reopened]
    counts = [report(s)["totalCount"] for s in states]
    erc = [s["erc"]["totalCount"] for s in states]
    result = dict(drc=counts, erc=erc, openTracks=[len(open_tracks(s)) for s in states],
                  fills=[obs["fills"], obs["cutFills"], edited["fills"]])
    lines = baseline["pcb"]["lines"]
    unchanged = []
    segments = []
    for state in states[2:]:
        protect(baseline, state)
        check(canon(report(baseline)["violations"]) == canon(report(state)["violations"])
              and report(baseline)["totalCount"] == report(state)["totalCount"], "residual DRC")
        current = state["pcb"]["lines"]
        unchanged.append(drift(lines, current, obs["choice"]) == 0)
        segments.append(Counter(map(line, current)) == Counter(map(line, lines)))
    check(all(unchanged), "unselected trace drift")
    exact(edited["repaired"], reopened)
    result.update(unselectedUnchanged=True, sameSegments=all(segments),
                  copperEquivalent=True, reopened=True, strict=all(segments))
    return result
