"""Offline oracle. Never call from a predictor or give it the reference pair."""
from decimal import Decimal
from pathlib import Path
import re
import sys
from xml.etree.ElementTree import ParseError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "function09"))
from functional import parse_pair, electrical_data
from recover import connectivity, serial, check
from residual import xy, pose, geometry
from bench_power import fingerprint


def _value(kind, raw):
    # Enforce compatible units. Unknown manufacturer suffixes remain literal.
    suffix = r"(?:[oO][hH][mM]|Ω)?" if kind == "R" else "F?"
    m = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([pnuµkKM]?)" + suffix, raw or "")
    if not m:
        return raw
    scale = {"p":-12,"n":-9,"u":-6,"µ":-6,"":0,"k":3,"K":3,"M":6}[m[2]]
    return Decimal(m[1] + "e" + str(scale))


def _read(pair):
    check(set(pair) == {"sch", "brd"}, "pair required")
    raw = parse_pair(pair)
    check(all(root.tag == "eagle" for root in raw.values()), "EAGLE only")
    doc = electrical_data(raw)
    a, b, _, expected, actual, _ = connectivity(doc)
    check(a and b and expected, "empty circuit")
    # Original boards may have unrelated, intentionally unused pads. They
    # remain covered by the full-document comparison below.
    for key, net in expected.items():
        check(key[0] in b and [n for n,_ in actual[key]] == [net], "wrong PCB contact")
    return raw, doc, a, b, expected


def _sites(state, names):
    raw, doc, parts, elems, expected = state
    seen = {}
    for ref in names:
        check(re.fullmatch(r"[RC][0-9]+", ref), "only passives can be relabelled")
        part, foot = parts[ref], elems[ref]
        inst, = [i for i in doc["sch"].findall(".//instances/instance") if i.get("part") == ref]
        value = _value(ref[0], part.get("value"))
        check(isinstance(value, Decimal) and value == _value(ref[0], foot.get("value")), "value drift")
        links = geometry(doc, part, inst, foot)
        check(len(links) == 2 and len({row[1] for row in links}) == 2, "unsupported device")
        ends = sorted((pose(ds, inst, xy(inst)), pose(dt, foot, xy(foot)), expected[ref,pad], pin, pad)
                      for pin,pad,ds,dt in links)
        check(ends[0][2] != ends[1][2], "indistinguishable terminals")
        key = (ref[0], xy(inst), xy(foot), tuple(e[:3] for e in ends))
        check(key not in seen, "ambiguous location")
        seen[key] = (ref, ends)
    return seen


def _normalize(state, mapped):
    raw, _, _, _, _ = state
    for root in raw.values():
        for x in root.iter():
            if x.tag == "wire" and not x.get("curve"):
                points = sorted((Decimal(x.get("x"+k)), Decimal(x.get("y"+k))) for k in "12")
                for k,(u,v) in zip("12", points):
                    x.set("x"+k, str(u.normalize()))
                    x.set("y"+k, str(v.normalize()))
            key = {"part":"name", "element":"name", "instance":"part",
                   "pinref":"part", "contactref":"element"}.get(x.tag)
            ref = x.get(key) if key else ""
            if ref and re.fullmatch(r"[RC][0-9]+", ref) and x.tag in ("part", "element"):
                v = _value(ref[0], x.get("value"))
                if isinstance(v, Decimal):
                    x.set("value", str(v.normalize()))
            if ref in mapped:
                target, ends = mapped[ref]
                x.set(key, target)
                if x.tag in ("instance","element","part"):
                    # Physical poses are already checked, including terminal coordinates.
                    for attr in ("x","y","rot","smashed"):
                        x.attrib.pop(attr, None)
                    for child in x.findall("attribute"):
                        if child.get("name") in ("NAME","VALUE","PROD_ID"):
                            x.remove(child)
                elif x.tag in ("pinref","contactref"):
                    field, column = ("pin",3) if x.tag == "pinref" else ("pad",4)
                    i, = [i for i, terminal in enumerate(ends) if terminal[column] == x.get(field)]
                    x.set(field, str(i))
            x.attrib = dict(sorted(x.attrib.items()))
    return fingerprint(serial(raw))


def equivalent(original: dict[str,bytes], saved: dict[str,bytes]) -> bool:
    """Strict unselected-content check with scoped passive renaming and physical terminal matching."""
    try:
        left, right = _read(original), _read(saved)
        missing = left[2].keys() - right[2].keys()
        added = right[2].keys() - left[2].keys()
        if missing != left[3].keys() - right[3].keys() or added != right[3].keys() - left[3].keys():
            return False
        if not all(re.fullmatch(r"[RC]9[0-9]{4}", r) and int(r[1:]) > 90000 for r in added):
            return False
        a, b = _sites(left, missing), _sites(right, added)
        if a.keys() != b.keys():
            return False
        before = {ref:(ref, ends) for ref,ends in a.values()}
        after = {ref:(a[site][0], ends) for site,(ref,ends) in b.items()}
        return _normalize(left, before) == _normalize(right, after)
    except (ArithmeticError, ParseError, ValueError, KeyError, AttributeError, TypeError,
            IndexError, StopIteration, OverflowError, RecursionError):
        return False
