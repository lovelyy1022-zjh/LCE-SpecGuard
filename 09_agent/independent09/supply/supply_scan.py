"""Resolve resistor discrepancies using pinned assembly data, manufacturer facts and footprint evidence."""
from collections import Counter, defaultdict
import csv
from decimal import Decimal
from hashlib import sha256
import io
import json
from pathlib import Path
import re
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
PINS = {
    "sources": "dda05d9435103a530401d87b5282d74b986b7c27bd26dcd95c390100ded5e5e2",
    "panasonic": "0da4c60d86291219a221aad3507d11cd4d3074280ffd6517c6f322f4601e2451",
}


def hash_bytes(b):
    return sha256(b).hexdigest()


def read_asset(name):
    blob = (HERE / (name + ".json")).read_bytes().replace(b"\r\n", b"\n")
    if hash_bytes(blob) != PINS[name]:
        raise ValueError("supply data changed")
    return json.loads(blob)


def ohms(s):
    s = re.sub(r"^(\d+)([kKM])(\d+)$", r"\1.\3\2", s.strip())
    m = re.fullmatch(r"(\d*\.?\d+)\s*([kKM]?)\s*(?:[ΩΩ]|ohm)?", s.strip(), re.I)
    if not m or m[2] == "m":
        return None
    return Decimal(m[1]) * {"K": 1000, "M": 1000000, "": 1}[m[2].upper()]


def table(data):
    return list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))


def unique(seq):
    result = {}
    for name, item in seq:
        if name in result or not name:
            raise ValueError("duplicate or missing ref")
        result[name] = item
    return result


def index(pair):
    sch, brd = (ET.fromstring(pair[key]) for key in ("sch", "brd"))
    parts = unique((p.get("name"), p) for p in sch.findall(".//parts/part"))
    elements = unique((p.get("name"), p) for p in brd.findall(".//elements/element"))
    links = []
    for root, path, tag, obj, pad in ((sch, ".//nets/net", "pinref", "part", "pin"),
                                     (brd, ".//signals/signal", "contactref", "element", "pad")):
        mapping = defaultdict(list)
        for net in root.findall(path):
            for node in net.iter(tag):
                mapping[node.get(obj)].append((node.get(pad), net.get("name")))
        links.append(mapping)
    return parts, elements, links


def parse_bom(raw, title):
    rows = table(raw)
    if rows[0][0] != title or rows[2][:5] != [
        "Quantity", "Reference Designator", "Description", "Mfg", "Mfg Part No."
    ]:
        raise ValueError("BOM revision or schema mismatch")
    out = {}
    for row in rows[3:]:
        if not row or not re.match(r"R\d+", row[1]):
            continue
        qty, group, desc, manufacturer, code = row[:5]
        refs = [v.strip() for v in group.split(",")]
        if int(qty) != len(refs) or set(out).intersection(refs) or len(set(refs)) != len(refs):
            raise ValueError("duplicate or miscounted resistor")
        value = re.fullmatch(r"RES SMD ([\d.]+[KM]?) OHM ([\d.]+)% .+ (\d{4})", desc)
        for ref in refs:
            if not re.fullmatch(r"R\d+", ref):
                raise ValueError("bad designator")
            out[ref] = dict(mpn=code.replace("-", ""), vendor=manufacturer,
                            ohms=ohms(value[1]) if value else None,
                            package=value[3] if value else None, tol=float(value[2]) if value else None)
    return out


def placement(data, elements, refs):
    rows = table(data)
    if rows[1][:3] != ["# DESIGNATOR", "X_LOC", "Y_LOC"] or rows[1][8:11] != [
        "VALUE", "FOOTPRINT", "POPULATE"
    ]:
        raise ValueError("unknown assembly schema")
    xy = unique((row[0], row) for row in rows[2:] if row and row[0])
    # MacroFab coordinates are mils. Infer translation from shared physical anchors, never values.
    delta = {}
    for r in refs.keys() & xy.keys() & elements.keys():
        el = elements[r]
        if xy[r][9] == el.get("package"):
            delta[r] = tuple(round(float(xy[r][i]) - float(el.get(k)) / 0.0254, 1)
                             for i, k in ((1, "x"), (2, "y")))
    common = Counter(delta.values()).most_common(1)
    if not common or common[0][1] < 3 or 2 * common[0][1] <= len(refs):
        return xy, set()
    return xy, {ref for ref, value in delta.items() if value == common[0][0]}

def mouser(data, links):
    rows = table(data)
    if rows[0] != ["References", "Qty", "Description", "Mouser"]:
        raise ValueError("unexpected order list")
    marked = [list(map(str.strip, line.split("|"))) for line in links.decode("utf8").splitlines()[2:]]
    out = {}
    for ref, qty, desc, order in rows[1:]:
        if not re.fullmatch(r"R\d+", ref):
            continue
        v, kind, case = desc.split()
        if ref in out or qty != "1" or kind != "Resistor":
            raise ValueError("unsupported order row")
        mpn = order.removeprefix("667-")
        expected = f"[{order}](https://www.mouser.com/ProductDetail/Panasonic/{mpn}?"
        matched = [x for x in marked if len(x) == 5 and x[2] == ref]
        if len(matched) != 1 or matched[0][:4] != [f"{v} Resistor", qty, ref, case] or \
                not matched[0][4].startswith(expected):
            raise ValueError("inconsistent manufacturer link")
        out[ref] = dict(mpn=mpn.replace("-", ""), vendor="Panasonic Electronic Components",
                        ohms=ohms(v), package=case[1:], tol=None)
    return out


def structure(pair):
    sch, brd = (ET.fromstring(pair[key]) for key in ("sch", "brd"))
    for x in sch.findall(".//parts/part") + brd.findall(".//elements/element"):
        if re.fullmatch(r"R\d+", x.get("name", "")):
            x.attrib.pop("value", None)
    return hash_bytes(b"".join(ET.tostring(x) for x in (sch, brd)))


def load_bundle(root, board):
    """Use the evidence directory only. A bundle contains no source EAGLE drawings."""
    entry = read_asset("sources")["boards"][board]
    bundle = dict(board=board, revision=entry["revision"])
    for key in ("bom", "xy", "links"):
        if key in entry["files"]:
            bundle[key] = (Path(root) / entry["files"][key]["path"]).read_bytes()
    return bundle


def assess(pair, bundle):
    if not bundle:
        return {}
    row = read_asset("sources")["boards"][bundle["board"]]
    if bundle["revision"] != row["revision"] or structure(pair) != row["structure"]:
        raise ValueError("unbound or stale board")
    for key in ("bom", "xy", "links"):
        if key in row["files"] and hash_bytes(bundle[key]) != row["files"][key]["sha256"]:
            raise ValueError("evidence integrity")
    parts, elements, links = index(pair)
    db = read_asset("panasonic")
    if "xy" in row["files"]:
        items = parse_bom(bundle["bom"], row["title"])
        xy, aligned = placement(bundle["xy"], elements, items)
    else:
        items = mouser(bundle["bom"], bundle["links"])
        xy, aligned = None, None
    output = {}
    for ref, item in items.items():
        mpn = item["mpn"]
        if item["ohms"] is None or item["ohms"] == 0:
            continue
        m = db.get(mpn)
        if not m:
            output[ref] = dict(state="conflict", mpn=mpn, reason="unsupported model", value=None)
            continue
        value = Decimal(str(m["ohms"]))
        reason = ""
        part, element = parts.get(ref), elements.get(ref)
        a, b = [sorted(x[ref]) for x in links]
        if item["vendor"] != "Panasonic Electronic Components" or item["ohms"] != value or \
                item["package"] != m["package"] or item["tol"] not in (None, m["tol"]):
            reason = "catalog disagreement"
        elif part is None or element is None or element.get("package") != "R" + m["package"] or \
                not part.get("device", "").endswith(m["package"]):
            reason = "missing or wrong footprint"
        elif len(a) != 2 or a != b or a[0][0] == a[1][0] or a[0][1] == a[1][1]:
            reason = "pin mismatch"
        elif xy is not None and not aligned:
            reason = "ambiguous placement registration"
        elif xy is not None and ref not in xy:
            reason = "no placement"
        elif xy is not None and xy[ref][10] != "1":
            reason = "DNP"
        elif xy is not None and (ref not in aligned or ohms(xy[ref][8]) != value or
                                 xy[ref][4] != "1" or "M" in element.get("rot", "R0") or
                                 float(xy[ref][3]) % 180 != float(element.get("rot", "R0")[1:]) % 180):
            reason = "placement mismatch"
        elif part.get("value") != element.get("value") or ohms(part.get("value", "")) is None or \
                ohms(part.get("value", "")) != ohms(element.get("value", "")):
            reason = "not a synchronized numeric pair"
        matches = not reason and ohms(part.get("value", "")) == value
        output[ref] = dict(state="conflict" if reason else ("match" if matches else "proposal"),
                           value=None if reason else m["ohms"], mpn=mpn, reason=reason)
    return output


def inspect(pair, bundle=None):
    return {ref: item for ref, item in assess(pair, bundle).items() if item["state"] != "match"}


def update(pair, values):
    """Replace exactly one XML value attribute per selected resistor on each side."""
    changed = dict(pair)
    for ref, value in sorted(values.items()):
        if not re.fullmatch(r"R\d+", ref) or ohms(value) is None or ohms(value) <= 0:
            raise ValueError("bad value edit")
        for key, tag in (("sch", "part"), ("brd", "element")):
            pattern = (fr'(<{tag}\s+name="{ref}"[^>]*?\svalue=")[^"]*(")').encode()
            changed[key], count = re.subn(pattern, lambda m: m[1] + value.encode() + m[2], changed[key])
            if count != 1:
                raise ValueError("non-unique substitution")
    return changed


def repair(pair, bundle, destination):
    """Write a local candidate only. Never authorize the whole board."""
    before = inspect(pair, bundle)
    values = {r: str(x["value"]) for r, x in before.items() if x["state"] == "proposal"}
    if not values:
        return []
    parts, _, _ = index(pair)
    candidate = update(pair, values)
    dest = Path(destination)
    dest.mkdir(exist_ok=False)
    for k in ("sch", "brd"):
        with (dest / ("board." + k)).open("xb") as f:
            f.write(candidate[k])
    reopened = {k: (dest / ("board." + k)).read_bytes() for k in ("sch", "brd")}
    after = assess(reopened, bundle)
    if reopened != candidate or any(after[r]["state"] != "match" for r in values):
        raise ValueError("write or readback failed")
    inverse = update(reopened, {r: parts[r].get("value") for r in values})
    if inverse != pair:
        raise ValueError("inverse mismatch")
    with (dest / "verified.json").open("x", encoding="utf8") as f:
        json.dump({k: hash_bytes(v) for k, v in reopened.items()}, f, sort_keys=True)
    return sorted(values)
