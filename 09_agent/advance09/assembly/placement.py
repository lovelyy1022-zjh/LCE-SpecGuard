"""Register independent CAM component centres to surviving EAGLE landmarks.

A fitted transform can rotate and translate millimetres. Neither scale, shear,
face nor handedness may be adjusted to make a questionable assembly file fit.
"""
from collections import Counter
from math import cos, sin, radians, atan2, degrees
from pathlib import Path
from statistics import median
import re
import sys

_AGENT = str(Path(__file__).resolve().parents[2])
if _AGENT not in sys.path:
    sys.path.insert(0, _AGENT)
from staged09.production import placement as prior
from advance09.assembly import bom

_XY = .01
_ANGLE = .1
_LIMIT = 64


def load(raw, *, side=None, unit=None):
    rows = prior.load(raw, side=side, unit=unit)
    for ref, row in rows.items():
        kind = ref[0] if prior._RC.fullmatch(ref) else ""
        q, v, t = bom.rated(kind, row["label"])
        row.update(q=q, voltage=v, tolerance=t)
    return rows


def _difference(a, b):
    return (a-b+180) % 360 - 180


def _spin(x, y, angle):
    a = radians(angle)
    return x*cos(a) - y*sin(a), x*sin(a) + y*cos(a)


def _actual(element):
    orientation = re.fullmatch(r"S?(M?)R(.+)", element.get("rot", "R0"))
    prior._require(orientation, "unsupported orientation")
    return (prior._number(element.get("x", "")), prior._number(element.get("y", "")),
            prior._angle(orientation[2]), "back" if orientation[1] else "front")


def _mapped(row, transform):
    angle, dx, dy = transform
    x, y = _spin(row["x"], row["y"], angle)
    rot = row["rotation"] + (angle if row["side"] == "front" else -angle)
    return x + dx, y + dy, rot % 360


def _consistent(row, target, transform):
    x, y, angle = _mapped(row, transform)
    return (target[3] == row["side"] and abs(_difference(angle, target[2])) <= _ANGLE + 1e-9
            and max(abs(x-target[0]), abs(y-target[1])) <= _XY + 1e-9)


def _fit(labels, candidates):
    """Circular mean of a majority orientation cluster followed by median offsets."""
    if len(labels) < 3:
        return
    diffs = []
    for key in labels:
        row, target = candidates[key]
        sign = 1 if row["side"] == "front" else -1
        diffs.append(sign * _difference(target[2], row["rotation"]))
    principal = max(Counter(round(d % 360, 1) for d in diffs).items(),
                    key=lambda item: (item[1], -item[0]))[0]
    cluster = [radians(a) for a in diffs if abs(_difference(a, principal)) <= _ANGLE + 1e-9]
    if len(cluster) * 2 <= len(labels):
        return
    theta = degrees(atan2(sum(map(sin, cluster)), sum(map(cos, cluster))))
    if abs(theta) < 1e-9:
        theta = 0.0
    tx, ty = [], []
    for key in labels:
        row, target = candidates[key]
        x, y = _spin(row["x"], row["y"], theta)
        tx.append(target[0] - x)
        ty.append(target[1] - y)
    return theta, median(tx), median(ty)


def _verify_frame(candidates, sample, mismatched, excluded):
    labels = [k for k in sample if k != excluded]
    frame = _fit(labels, candidates)
    if frame is None:
        return None, 0, len(labels) + len(mismatched)
    support = [k for k in labels if _consistent(*candidates[k], frame)]
    refined = _fit(support, candidates)
    if refined is None:
        return None, len(support), len(labels)-len(support)+len(mismatched)
    anchors = {k: target[:2] for k, (row, target) in candidates.items()
               if k != excluded and _consistent(row, target, refined)}
    outliers = len(candidates) - int(excluded in candidates) - len(anchors) + len(mismatched)
    # Require four good landmarks per unrelated mismatch. A matched target
    # never contributes to its own support or hides a conflict at that target.
    valid = len(anchors) >= 4 * outliers and prior._triangle({k: anchors[k] for k in labels if k in anchors})
    return refined if valid else None, len(anchors), outliers


def _face(selected, board, schematic):
    absent = {ref for ref in selected.keys()-board.keys() if not ref.isdigit()}
    ambiguous = len(absent) > 3 or any(not prior._RC.fullmatch(ref) for ref in absent)
    candidates, mismatched, actual = {}, set(), {}
    for ref, row in selected.items():
        if ref.isdigit() or ref not in board:
            continue
        element = board[ref]
        target = actual[ref] = _actual(element)
        if (target[3] != row["side"] or element.get("package") != row["package"]
                or ref not in schematic):
            mismatched.add(ref)
            continue
        if row["label"] and all(n.get("value", "").strip() == row["label"]
                                for n in (element, schematic[ref])):
            candidates[ref] = row.copy(), target
        else:
            mismatched.add(ref)

    # Fixed, evenly distributed sample, not chosen by agreement with this face.
    keys = sorted(candidates)
    sample = (keys if len(keys) <= _LIMIT else
              [keys[(len(keys)-1)*n//(_LIMIT-1)] for n in range(_LIMIT)])
    cache = {}
    for ref, row in selected.items():
        excluded = ref if ref in sample else None
        if excluded not in cache:
            cache[excluded] = _verify_frame(candidates, sample, mismatched, excluded)
        frame, anchors, errors = cache[excluded]
        if frame and ref in candidates and excluded is None and _consistent(row, actual[ref], frame):
            # A non-sampled target did not influence calibration, but omit it
            # from the minimum count as well.
            anchors -= 1
            if anchors < 4 * errors:
                frame = None
        local = ref in mismatched or bool(frame and ref in actual and not _consistent(row, actual[ref], frame))
        strength = bool(frame and not ambiguous and not local and not ref.isdigit())
        reason = ("identity" if ref.isdigit() or local else "population" if ambiguous else
                  "no_consensus" if not frame else "")
        row.update(anchors=anchors, conflicts=errors + int(ambiguous), strong=strength,
                   transform=None, reason=reason, localConflict=local)
        if not strength:
            continue
        x, y, angle = _mapped(row, frame)
        theta, dx, dy = frame
        row.update(x=round(x, 9), y=round(y, 9), rotation=round(angle, 9) % 360,
                   unit="mm", transform=dict(angle=theta, dx=dx, dy=dy))


def register(sides, pair):
    """Promote only directly calibrated rows. All unregistered coordinates remain weak."""
    if not sides:
        return {}
    prior._require(isinstance(sides, dict) and set(sides) <= set(prior._SIDES), "invalid faces")
    result = {}
    for side in prior._SIDES:
        current = load(sides.get(side), side=side)
        prior._require(not result.keys() & current.keys(), "reference on both faces")
        result.update(current)
    if not result:
        return {}
    board = prior._indexed(pair["brd"], ".//elements/element")
    sch = prior._indexed(pair["sch"], ".//parts/part")
    for side in prior._SIDES:
        _face({k: row for k, row in result.items() if row["side"] == side}, board, sch)
    return result
