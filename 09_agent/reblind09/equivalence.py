"""Post-run EAGLE comparison only. Gold must never enter a predictor.

The field09 strict score remains separate. This metric adds exact R/C unit
conversion, then relaxes only named lost sites. Original reference numbers or
unused R/C90001..99999, <=0.0002 mm centre and terminal displacement on both
sides, presentation and missing purchasing metadata are eligible. A half-turn
requires a nonpolar, symmetric two-terminal part and identical physical net
endpoints after mapping through its library. It does not certify poured copper,
manufacturer ratings, or an unspecified replacement part.
"""
from fractions import Fraction
from math import cos, dist, isfinite, radians, sin
from pathlib import Path
import re
import sys
from xml.etree.ElementTree import ParseError

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from field09.blind import _objects, _parse, _view

_TOL = .0002
_PURCHASE = {"MPN", "PROD_ID", "LCSC", "MANUFACTURER_PART_NUMBER", "SUPPLIER_PART_NUMBER"}
_ID = {"part":"name", "instance":"part", "element":"name", "pinref":"part", "contactref":"element"}


def _check(condition, reason):
    if not condition:
        raise ValueError(reason)


def _one(nodes):
    item, = nodes
    return item


def _value(ref, raw):
    if not raw or len(raw) > 80:
        return None
    t = raw.strip().replace("μ", "u").replace("µ", "u")
    if ref[0] == "R":
        suffix = r"(?:Ω|(?i:ohms?))?"
        units = {"":0, "R":0, "r":0, "k":3, "K":3, "M":6, "m":-3}
    else:
        suffix = r"[fF]?"
        units = {"F":0, "f":0, "p":-12, "P":-12, "n":-9, "N":-9, "u":-6, "U":-6, "m":-3}
    match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?|\.[0-9]+) *([A-Za-z]?)([0-9]*)"
                         + suffix + r"(\+?/[0-9]+V\+?)?", t)
    if (not match or match[2] not in units
            or (match[2] in ("F","f") and (match[3] or not re.fullmatch(r"[0-9.]+ *[fF](?:\+?/\d+V\+?)?", t)))
            or (match[3] and ("." in match[1] or not match[2]))):
        return None
    base = match[1] + ("."+match[3] if match[3] else "")
    return Fraction(base) * Fraction(10)**units[match[2]], match[4] or ""


def _xy(obj):
    xy = float(obj.attrib["x"]), float(obj.attrib["y"])
    _check(all(isfinite(v) and abs(v) < 1e6 for v in xy), "invalid coordinates")
    return xy


def _rotation(obj):
    match = re.fullmatch(r"S?(M?)R(-?[0-9]{1,5}(?:\.[0-9]+)?)", obj.get("rot", "R0"))
    _check(match is not None, "unsupported rotation")
    return bool(match[1]), Fraction(match[2]) % 360


def _pose(instance, terminal):
    mirror, angle = _rotation(instance)
    a = radians(float(angle))
    x, y = _xy(terminal)
    cx, cy = _xy(instance)
    return (cx + (-1 if mirror else 1)*(x*cos(a)-y*sin(a)), cy + x*sin(a)+y*cos(a))


def _near(x, y):
    return dist(x,y) <= _TOL + 1e-10


def _lib(root, item):
    return _one(lib for lib in root.findall(".//libraries/library")
                if lib.get("name") == item.attrib["library"] and
                (not item.get("library_urn") or lib.get("urn") == item.get("library_urn")))


def _names(nodes):
    result = {x.attrib["name"]:x for x in nodes}
    _check(len(result) == len(nodes) == 2 and all(result), "ambiguous terminals")
    return result


def _site(doc, objects, ref):
    parts, elements, contacts = objects
    p, e = parts[ref], elements[ref]
    inst = _one(i for i in doc["sch"].findall(".//instances/instance") if i.get("part")==ref)
    val = _value(ref,p.get("value"))
    _check(val is not None and val == _value(ref,e.get("value")), "unresolved value")
    lib = _lib(doc["sch"],p)
    ds = _one(x for x in lib.findall("devicesets/deviceset") if x.get("name")==p.attrib["deviceset"])
    gate = _one(ds.findall("gates/gate"))
    _check(gate.get("name") == inst.attrib["gate"] and ds.get("prefix",ref[0])==ref[0],
           "wrong gate or component kind")
    device = _one(x for x in ds.findall("devices/device") if x.get("name","")==p.get("device",""))
    _check(device.get("package") == e.attrib["package"], "device package conflict")
    symbol = _one(x for x in lib.findall("symbols/symbol") if x.get("name")==gate.attrib["symbol"])
    package = _one(x for x in _lib(doc["brd"],e).findall("packages/package")
                   if x.get("name")==e.attrib["package"])
    pins = _names(symbol.findall("pin"))
    pads = _names([x for x in package if x.tag in {"pad","smd"}])
    links = device.findall("connects/connect")
    mapping = {c.attrib["pin"]:c.attrib["pad"] for c in links if c.get("gate")==inst.get("gate")}
    _check(len(links)==2 and mapping.keys()==pins.keys() and set(mapping.values())==pads.keys(),
           "ambiguous library pin map")
    logical = [(pin.attrib["pin"], pin.attrib["gate"], net.attrib["name"])
               for net in doc["sch"].findall(".//nets/net") for pin in net.findall("segment/pinref")
               if pin.get("part")==ref]
    physical = {c.attrib["pad"]:name for name,_,c in contacts[ref]}
    _check(len(logical)==len(contacts[ref])==2 and {r[0] for r in logical}==pins.keys()
           and physical.keys()==pads.keys(), "missing or repeated terminal")
    ends = {}
    for pin, gate_id, net in logical:
        pad = mapping[pin]
        _check(net and net not in ends and gate_id==inst.get("gate") and physical[pad]==net,
               "pin/pad network discrepancy")
        ends[net] = pin, pad, _pose(inst,pins[pin]), _pose(e,pads[pad])
    for axis in (2,3):
        a,b = [ep[axis] for ep in ends.values()]
        _check(dist(a,b)>2*_TOL, "overlapping endpoints")
    return dict(ref=ref, part=p, element=e, instance=inst, value=val, ends=ends, pins=pins,
                pads=pads, package=package, symbol=symbol)


def _nonpolar(site):
    p = site["part"]
    ds = p.get("deviceset","").upper()
    name = site["symbol"].get("name","").upper()
    description = " ".join([ds,name,p.get("device",""),site["package"].get("name","")]).upper()
    if re.search("POL|ELECTRO|TANT|ELCO|CELEC|BATT|DIODE|TRIM|POT|THERM",description):
        return False
    family = r"R|RES|RESISTOR" if site["ref"][0]=="R" else r"C|CAP|CAPACITOR|CAP_CERAMIC"
    if not any(re.fullmatch(f"(?:{family})(?:[-_](?:EU|US))?",x) for x in (name,ds)):
        return False
    for table in (site["pins"], site["pads"]):
        if set(table) not in ({"1","2"}, {"P$1","P$2"}, {"A","B"}):
            return False
        a,b = table.values()
        if a.tag != b.tag or a.get("shape")=="offset":
            return False
        def shape(x):
            return {k:v for k,v in x.attrib.items() if k not in ("x","y","name","rot")}
        if shape(a) != shape(b) or a.get("direction","pas") != "pas":
            return False
        if not _near(_xy(a),tuple(-v for v in _xy(b))):
            return False
        ma,ra = _rotation(a)
        mb,rb = _rotation(b)
        if ma != mb or (ra-rb)%180:
            return False
    # A two-pad package may still contain asymmetric copper or drilled geometry.
    for obj in site["package"]:
        if obj.tag in ("pad","smd","description"):
            continue
        if obj.tag in ("hole","polygon","via") or obj.get("layer") in {str(i) for i in range(1,17)}:
            return False
    return True


def _compatible(a,b):
    if a["ref"][0]!=b["ref"][0] or a["value"]!=b["value"] or a["ends"].keys()!=b["ends"].keys():
        return False
    for tag, attrs in (("part",("library","library_urn","deviceset","device","technology")),
                       ("element",("library","library_urn","package")), ("instance",("gate",))):
        if any(a[tag].get(k) != b[tag].get(k) for k in attrs):
            return False
    turns = []
    for tag in ("instance","element"):
        m, r = _rotation(a[tag])
        n, s = _rotation(b[tag])
        if m != n or not _near(_xy(a[tag]),_xy(b[tag])):
            return False
        turns.append((r-s)%360)
    if turns != [0,0] and not (turns==[180,180] and _nonpolar(a) and _nonpolar(b)):
        return False
    for net, x in a["ends"].items():
        y = b["ends"][net]
        if not _near(x[2],y[2]) or not _near(x[3],y[3]):
            return False
        if (x[:2]==y[:2]) != (turns[0]==0):
            return False
    return True


def _attributes(site):
    purchase = {}
    for key in ("instance","element","part"):
        obj = site[key]
        if key != "part":
            for name in ("x","y","rot","smashed"):
                obj.attrib.pop(name,None)
        for attr in obj.findall("attribute"):
            field = attr.get("name","").upper()
            if field not in _PURCHASE | {"NAME","VALUE"}:
                continue
            _check(not len(attr) and not (attr.text or "").strip(), "complex attribute")
            value = attr.get("value","").strip()
            if field == "VALUE" and value and value.upper() != ">VALUE":
                _check(_value(site["ref"],value)==site["value"], "conflicting value display")
            if field in _PURCHASE:
                if value:
                    _check(purchase.setdefault(field,value)==value,"conflicting purchasing metadata")
            obj.remove(attr)
    return purchase


def _normalize_values(doc):
    for tag, ext in (("part","sch"),("element","brd")):
        for x in doc[ext].iter(tag):
            ref = x.get("name","")
            if re.fullmatch(r"[RC][0-9]+",ref) and "value" in x.attrib:
                raw = x.get("value")
                val = _value(ref, raw)
                # Disjoint encodings keep unmarked capacitors literal in the shared comparator.
                x.set("value", ("="+str(val)) if val is not None else "!"+raw)


def _match(gold, edited, sites):
    _check(isinstance(sites,(tuple,list)) and len(set(sites))==len(sites),"invalid sites")
    wanted = set()
    for site in sites:
        _check(re.fullmatch(r"(?:(?:lost|common|value):[RC]\d+|open:[RC]\d+\.[^.]+)",site),
               "unsupported intervention")
        if site.startswith("lost:"):
            wanted.add(site[5:])
    _check(set(gold)==set(edited)=={"sch","brd"},"expected a file pair")
    before, after = _parse(gold), _parse(edited)
    lhs, rhs = _objects(before), _objects(after)
    for site in sites:
        kind,suffix = site.split(":",1)
        ref,_,pad = suffix.partition(".")
        _check(ref in lhs[0] and ref in lhs[1], "absent reference in intervention")
        if kind=="open":
            _check(sum(c.get("pad")==pad for _,_,c in lhs[2].get(ref,())) == 1,
                   "missing or duplicate reference pad")
    removed = lhs[0].keys()-rhs[0].keys()
    added = rhs[0].keys()-lhs[0].keys()
    _check(lhs[0] and lhs[1] and wanted <= lhs[0].keys() & lhs[1].keys()
           and removed == lhs[1].keys()-rhs[1].keys() and removed <= wanted
           and added == rhs[1].keys()-lhs[1].keys() and len(added)==len(removed)
           and all(re.fullmatch(r"[RC]9[0-9]{4}",r) and int(r[1:])>90000 for r in added),
           "unapproved inventory change")
    left = {r:_site(before,lhs,r) for r in sorted(wanted)}
    right = {r:_site(after,rhs,r) for r in sorted((wanted - removed) | added)}
    unknown, used, assignments = [], set(), []
    for r,a in left.items():
        candidates = [b for k,b in right.items() if (k==r or (r in removed and k in added))
                      and _compatible(a,b)]
        _check(len(candidates)==1,"ambiguous or missing reconstruction")
        b = candidates[0]
        _check(b["ref"] not in used,"non-bijective reconstruction")
        used.add(b["ref"])
        assignments.append((r,a,b))
    # Do not normalize any pose before matching the last candidate.
    for r,a,b in assignments:
        old,new = _attributes(a), _attributes(b)
        _check(new.items() <= old.items(),"unsupported procurement change")
        unknown.extend(r+":"+name for name in old.keys()-new.keys())
        # Relabel only on the private comparison copy after all endpoint checks.
        for root in after.values():
            for obj in root.iter():
                key = _ID.get(obj.tag)
                if not key or obj.get(key) != b["ref"]:
                    continue
                obj.set(key, r)
                if obj.tag in ("pinref","contactref"):
                    field, i = ("pin",0) if obj.tag=="pinref" else ("pad",1)
                    net = _one(n for n,ep in b["ends"].items() if ep[i]==obj.get(field))
                    obj.set(field,a["ends"][net][i])
    _normalize_values(before)
    _normalize_values(after)
    _check(_view(before)[0] == _view(after)[0],"electrical or unrelated XML drift")
    return sorted(unknown)


def assess(gold, edited, sites):
    """Return a JSON-safe decision and procurement omissions, never input XML."""
    try:
        missing = _match(gold,edited,sites)
        return dict(equivalent=True, unknown=missing, reason="")
    except (ValueError, TypeError, KeyError, AttributeError, ArithmeticError, ParseError,
            RecursionError, LookupError, StopIteration) as exc:
        return dict(equivalent=False, unknown=[], reason=str(exc) if type(exc)==ValueError else "invalid pair")


def equivalent(gold, edited, sites):
    return assess(gold,edited,sites)["equivalent"]
