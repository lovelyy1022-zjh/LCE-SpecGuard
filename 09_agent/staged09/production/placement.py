"""Independent registration of EAGLE assembly pick-and-place files against unedited landmarks.

Units and rotation are never inferred from BOM labels or fitted by searching
arbitrary transforms. Only the native millimetre, R/MR frame may be promoted.
"""
import csv
import re
from xml.etree import ElementTree as ET

if __package__:
    from .bom import quantity
else:
    from bom import quantity

_SIDES = ("front", "back")
_DECIMAL = re.compile(r"[+-]?\d{1,6}(?:\.\d{1,8})?")
_RC = re.compile(r"[RC]\d+")
_XY = 0.01
_ANGLE = 0.1


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _number(s):
    _require(_DECIMAL.fullmatch(s), "expected finite decimal with no unit suffix")
    return float(s)


def _angle(s):
    angle = _number(s)
    _require(abs(angle) <= 360, "ambiguous rotation")
    return angle % 360


def _ref(token):
    ref = token.upper()
    if re.fullmatch(r"[0-9]{1,9}", ref):
        return ref  # Mechanical numeric designators remain weak and never count as anchors.
    _require(re.fullmatch(r"[A-Z_$#][A-Z0-9_$#.+-]{0,79}", ref) and
             not re.search(r"\d[_+-]\d+$", ref) and
             not re.fullmatch(r"(?:PANEL|PCB|BOARD)\d+[_-].+", ref),
             "ambiguous or panel designator")
    return ref


def load(raw: bytes, *, side=None, unit=None):
    """Read one headerless EAGLE placement list. Its coordinates alone remain weak evidence."""
    if raw is None or raw == b"":
        return {}
    _require(isinstance(raw, bytes) and len(raw) <= 4_000_000 and b"\0" not in raw, "invalid placement")
    _require(side in (*_SIDES, None) and unit in ("mm", None), "wrong face or unit")
    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        decoded = raw.decode("cp1252")
    rows, coords = {}, set()
    delim = None
    for line in decoded.splitlines():
        if not line.strip():
            continue
        if delim is None:
            delim = "\t" if "\t" in line else ","
        try:
            cells = [x.strip() for x in next(csv.reader([line], delimiter=delim, strict=True, skipinitialspace=True))]
        except csv.Error as exc:
            raise ValueError("invalid placement CSV") from exc
        _require(len(cells) == 6, "expected Ref, X, Y, Rotation, Value, Package")
        code, x, y, angle, label, package = cells
        ref = _ref(code)
        _require(ref not in rows and package and len(rows) < 20000, "duplicate or missing placement")
        point = (_number(x), _number(y))
        _require(point not in coords, "overlapping placement centres")
        coords.add(point)
        rows[ref] = dict(x=point[0], y=point[1], rotation=_angle(angle), side=side,
                         package=package, label=label, unit=unit, strong=False,
                         q=quantity(ref[0], label) if _RC.fullmatch(ref) else None)
    return rows


def _indexed(raw, path):
    _require(isinstance(raw, bytes) and len(raw) <= 32_000_000 and b"<!ENTITY" not in raw,
             "invalid EAGLE input")
    try:
        doc = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise ValueError("invalid EAGLE document") from exc
    _require(not doc.findall(".//panel") and len(doc.findall(".//board")) <= 1 and
             len(doc.findall(".//elements")) <= 1, "multiple boards or panels")
    result = {}
    for node in doc.findall(path):
        ref = node.get("name", "").strip().upper()
        _require(ref and ref not in result, "ambiguous EAGLE reference")
        result[ref] = node
    return result


def _matches(row, element):
    marker = re.fullmatch(r"S?(M?)R(.+)", element.get("rot", "R0"))
    _require(marker, "unsupported EAGLE orientation")
    angle = _angle(marker[2])
    delta = abs((row["rotation"] - angle + 180) % 360 - 180)
    return (row["side"] == ("back" if marker[1] else "front") and
            row["package"] == element.get("package") and delta <= _ANGLE + 1e-9 and
            all(abs(row[k] - _number(element.get(k, ""))) <= _XY + 1e-9 for k in ("x", "y")))


def _triangle(points, omit=None):
    """Choose a deterministic spread of independent anchors, excluding a possible target."""
    usable = [key for key in points if key != omit]
    if len(usable) < 3:
        return set()
    a = min(usable)
    x, y = points[a]
    b = max(usable, key=lambda k: (points[k][0] - x) ** 2 + (points[k][1] - y) ** 2)
    dx, dy = points[b][0] - x, points[b][1] - y

    def area(key):
        u, v = points[key]
        return abs(dx * (v - y) - dy * (u - x))

    c = max(usable, key=area)
    return {a, b, c} if area(c) >= 2.0 else set()


def register(sides: dict[str, bytes], pair: dict[str, bytes]):
    """Check each face against the remaining EAGLE pair. A weak row cannot place a part.

    Structural ambiguity, malformed numbers or duplicate names reject the table.
    Any geometric disagreement on an existing part vetoes promotion on the face.
    For every target require three other non-collinear, unchanged landmarks.
    """
    if not sides:
        return {}
    _require(isinstance(sides, dict) and set(sides) <= set(_SIDES), "invalid faces")
    rows = {}
    for side in _SIDES:
        current = load(sides.get(side), side=side)
        _require(not rows.keys() & current.keys(), "reference on both faces")
        rows.update(current)
    if not rows:
        return {}
    board = _indexed(pair["brd"], ".//elements/element")
    schematic = _indexed(pair["sch"], ".//parts/part")
    for side in _SIDES:
        selected = {ref: row for ref, row in rows.items() if row["side"] == side}
        points = {}
        missing = {r for r in selected.keys() - board.keys() if not r.isdigit()}
        # Multiple unrelated populations cannot be reconciled as one twin omission.
        conflicts = int(len(missing) > 3 or any(not _RC.fullmatch(r) for r in missing))
        for ref, row in selected.items():
            if ref.isdigit() or ref not in board:
                continue
            element = board[ref]
            if not _matches(row, element):
                conflicts += 1
                continue
            if ref not in schematic:
                continue
            # A missing or relabelled component cannot be its own reference.
            if not row["label"] or not all(
                    n.get("value", "").strip() == row["label"] for n in (element, schematic[ref])):
                continue
            points[ref] = (row["x"], row["y"])
        frame = _triangle(points)
        for ref, row in selected.items():
            independent = _triangle(points, ref) if ref in frame else frame
            row["anchors"] = len(points) - int(ref in points)
            row["conflicts"] = conflicts
            row["strong"] = bool(not ref.isdigit() and not conflicts and independent)
            if row["strong"]:
                row["unit"] = "mm"
    return rows
