"""Bound external purchase and assembly evidence. Nothing here authorizes a complete board."""
import csv
from decimal import Decimal as Dec
from hashlib import sha256
import io
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

HERE = Path(__file__).resolve().parent
OLD = HERE.parents[1] / "oneside09"
if str(OLD) not in sys.path:
    sys.path.insert(0, str(OLD))
import one_proof as op

PINS = {"sources": "5f396c5d75d272139c0ae205c4db9166705a8ffb8a25eca95d069a453ebed6a5", "parts": "28b43c3d119fd388f580884dbfb07a91b6629c226c496e1a404846ad177d9d71"}


def digest(blob):
    return sha256(blob).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def asset(name):
    raw = (HERE / (name + ".json")).read_bytes().replace(b"\r\n", b"\n")
    require(digest(raw) == PINS[name], "unapproved source index")
    return json.loads(raw)


def shape(pair):
    """Version fingerprint of both XML trees with all discrete R/C markings masked."""
    objects = []
    for key in ("sch", "brd"):
        doc = ET.fromstring(pair[key])
        for x in doc.findall(".//parts/part") + doc.findall(".//elements/element"):
            if re.fullmatch(r"[CR][0-9]+", x.get("name", "")):
                x.attrib.pop("value", None)
        for x in doc.iter():
            if x.tail and not x.tail.strip():
                x.tail = None
            if x.text and not x.text.strip():
                x.text = None
        objects.append(ET.tostring(doc, encoding="utf-8"))
    return digest(b"\0".join(objects))


def load_bundle(root, board):
    """Load only upstream evidence. No original schematic or PCB is accessed."""
    source = asset("sources")
    require(board in source["boards"], "unknown board")
    files = source["boards"][board]["files"]
    return dict(board=board, revision=source["revision"],
                data={k: (Path(root) / item["path"]).read_bytes()
                      for k, item in files.items() if k not in ("sch", "brd")})


def bind(pair, bundle):
    source = asset("sources")
    require(bundle.get("revision") == source["revision"], "wrong revision")
    board = bundle.get("board")
    require(board in source["boards"], "unknown board")
    entry = source["boards"][board]
    require(shape(pair) == entry["shape"], "board mismatch")
    data = bundle.get("data", {})
    require(set(data) == set(entry["files"]) - {"sch", "brd"}, "incomplete supply records")
    for key, raw in data.items():
        require(digest(raw) == entry["files"][key]["sha256"], "supply digest mismatch")
    return data


def csv_parts(data):
    reader = csv.reader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    require(next(reader, None) == ["Designator", "Manufacturer Part Number", "Quantity"], "schema")
    output = {}
    for row in reader:
        if not row:
            continue
        ref, code, qty = map(str.strip, row)
        require(ref not in output and ref and code and qty == "1", "quantity or duplicate reference")
        output[ref] = code.upper()
    return output


def assembly_parts(data):
    # Fixed-column CAM part list. Never interpret the library description as the installed value.
    lines = data.decode("utf8").splitlines()
    header, = [s for s in lines if s.startswith("Qty ") and "Parts" in s]
    offsets = [header.index(t) for t in ["Qty", "Value", "Device", "Package", "Parts", "Description"]]
    output = {}
    for s in lines:
        if not s or not s[0].isdigit():
            continue
        qty, label, _, package, refs = [s[a:b].strip() for a, b in zip(offsets, offsets[1:])]
        if not re.match(r"[RC]\d", refs):
            continue
        targets = [r.strip() for r in refs.split(",")]
        require(len(targets) == int(qty), "assembly quantity")
        for ref in targets:
            require(re.fullmatch(r"[RC]\d+", ref) and ref not in output, "ambiguous assembly reference")
            output[ref] = (label, package)
    return output


def placements(data):
    output = {}
    lines = data.decode("utf8").splitlines()
    require(any("Position (inch)" in s for s in lines), "unknown coordinate units")
    for line in lines:
        if not re.match(r"^[RC]\d+\s", line):
            continue
        m = re.fullmatch(r"([RC]\d+)\s+(\S+)\s+(\S+)\s+(\S+)\s+\(([-.\d]+) ([-.\d]+)\)\s+(\S+)\s*", line)
        require(m and m[1] not in output, "invalid placement row")
        output[m[1]] = (m[2], m[3], m[4], Dec(m[5]) * Dec("25.4"), Dec(m[6]) * Dec("25.4"), m[7])
    return output


def manufacturer(mpn):
    direct = asset("parts").get(re.sub("^ERJ-", "ERJ", mpn))
    if direct:
        return "R", direct["package"], direct["ohms"]
    # Only the observed series and order variants. This decodes a nominal, not product availability.
    m = re.fullmatch(r"VJ0603Y(473KXXAC|104KCXAC|103KXAAC|102KXAAC)", mpn)
    if m:
        return "C", "0603", int(m[1][:2]) * 10 ** int(m[1][2])
    return None


def nominal(text, kind):
    if kind == "R":
        text = text.upper().replace("OHM", "").replace(" ", "")
    v = op.dl.rated(text, kind)
    if not v or v[1] is not None or v[0] <= 0:
        return None
    return float(v[0])


def device_choice(part, kind):
    # Explicit device names may corroborate a purchase-only row, but cannot independently set a value.
    selector = part.get("deviceset", "")
    if kind == "R" and re.fullmatch(r"\d+(?:\.\d+)?[KM]?OHM", selector):
        return nominal(selector, kind)
    if kind == "C" and re.fullmatch(r"\d+(?:\.\d+)?[PNU]F", selector):
        return nominal(selector.lower(), kind)
    return None

def identity(ctx, ref, code, cam, xy):
    _, parts, doc, disputed, idx, _ = ctx
    require(ref in parts, "absent instance")
    p = parts[ref]
    require(op.dl.joined(p) and not op.dl.wires(p).intersection(disputed), "unresolved wiring")
    nodes = op.base._identity(doc, ref, p, idx)
    part, element = nodes[:2]
    fact = manufacturer(code)
    require(fact, "out of catalog")
    kind, physical, target = fact
    require(p["kind"] == ref[0] == kind, "wrong class")
    case = p["pkg"]
    # Only this library uses a suffix for its small alternative footprint.
    landed = "0402" if case == "R0402_B" and kind == "R" else op._case(kind, case)
    require(landed == physical and op._lands(idx, doc, element, physical), "footprint mismatch")
    for n in nodes:
        labels = op.base._attribute(n, op._CODE | {"PARTNO"})
        require(not ({op._code(x) for x in labels} - {op._code(code)}), "conflicting order")
        require(not (op.base._attribute(n, {"DNP", "DNI", "DNS"}) - {"NO", "0", "FALSE"}), "not populated")
    if cam is not None:
        require(ref in cam and ref in xy, "missing assembly row")
        label, assembly_case = cam[ref]
        mark, package, lib, x, y, rotation = xy[ref]
        require(nominal(label, kind) == nominal(mark, kind) == target, "assembly / catalog mismatch")
        require(assembly_case == package == case and lib == element.get("library"), "placement identity")
        require((x, y, rotation) == (Dec(element.get("x")), Dec(element.get("y")), element.get("rot", "R0")),
                "placement coordinates")
    else:
        require(device_choice(part, kind) == target, "purchase lacks matching selection")
    # The potentially damaged markings are exposed only after proving the requested nominal.
    old = nominal(part.get("value", ""), kind)
    require(old is not None and old == nominal(element.get("value", ""), kind), "not a synchronized pair")
    return target, old


def assess(pair, bundle):
    if bundle is None:
        return {}
    data = bind(pair, bundle)
    orders = csv_parts(data["csv"])
    cam = assembly_parts(data["assembly"]) if "assembly" in data else None
    xy = placements(data["placements"]) if "placements" in data else None
    ctx = op.base._parse(pair["sch"], pair["brd"])
    result = {}
    for ref, code in sorted(orders.items()):
        if not re.fullmatch(r"[RC]\d+", ref):
            continue
        try:
            q, observed = identity(ctx, ref, code, cam, xy)
            result[ref] = dict(state="match" if q == observed else "proposal", value=q, mpn=code, reason="")
        except (ValueError, LookupError, StopIteration, ArithmeticError, TypeError, AttributeError) as exc:
            result[ref] = dict(state="conflict", value=None, mpn=code, reason=str(exc) or "unconfirmed")
    return result


def inspect(pair, bundle=None):
    """Return only local proposals and evidence conflicts. Never count a conflict as an alarm."""
    return {r: a for r, a in assess(pair, bundle).items() if a["state"] != "match"}


def edit(pair, labels):
    candidate = dict(pair)
    for ref, text in sorted(labels.items()):
        require(re.fullmatch(r"[RC][0-9]+", ref) and re.fullmatch(r"[\w .µΩ+-]+", text), "bad substitution")
        for k, tag in (("sch", "part"), ("brd", "element")):
            pattern = (fr'(<{tag}\s+name="{ref}"[^>]*?\svalue=")[^"]*(")').encode()
            candidate[k], n = re.subn(pattern, lambda m: m[1] + text.encode() + m[2], candidate[k])
            require(n == 1, "unbound edit")
    return candidate


def read_pair(root):
    return {k: (Path(root) / ("board." + k)).read_bytes() for k in ("sch", "brd")}


def labels(pair, key, refs):
    tag = ".//parts/part" if key == "sch" else ".//elements/element"
    nodes = ET.fromstring(pair[key])
    return {r: nodes.find(f"{tag}[@name='{r}']").get("value") for r in refs}


def publish(staged, destination, before, after, claims, bundle):
    for k, payload in after.items():
        with (staged / ("board." + k)).open("xb") as f:
            f.write(payload)
    reopened = read_pair(staged)
    require(after == reopened, "readback drift")
    checked = assess(reopened, bundle)
    for r, q in claims.items():
        require(checked[r]["state"] == "match" and checked[r]["value"] == q, "unresolved issue")
    for k in before:
        require(edit(reopened, labels(before, k, claims))[k] == before[k], "unselected edit")
    proof = dict(board=bundle["board"], revision=bundle["revision"], scope="local-review",
                 claims=claims, artifacts={k: digest(v) for k, v in reopened.items()})
    with (staged / "verified.json").open("x", encoding="utf8") as f:
        json.dump(proof, f, sort_keys=True)
    require(not destination.exists() and not destination.is_symlink(), "destination exists")
    staged.rename(destination)


def repair(pair, bundle, dest):
    """Return selected refs. On failure no candidate directory is published."""
    actions = inspect(pair, bundle)
    claims = {ref: item["value"] for ref, item in actions.items() if item["state"] == "proposal"}
    if not claims:
        return []
    destination = Path(dest)
    require(not destination.exists() and not destination.is_symlink(), "destination exists")
    values = {r: format(q, "g") + ("p" if r[0] == "C" else "") for r, q in claims.items()}
    candidate = edit(pair, values)
    with TemporaryDirectory(prefix=".bom-", dir=destination.parent) as stage:
        staged = Path(stage) / "candidate"
        staged.mkdir()
        publish(staged, destination, pair, candidate, claims, bundle)
    return sorted(claims)
