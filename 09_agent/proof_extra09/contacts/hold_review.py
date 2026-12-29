"""Read-only post-study evidence for a single pin-disagreement hold.

The caller must separately prove the protected references are untouched and
the same evidence persists. This code never edits a contact or supplies power.
"""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from xml.etree.ElementTree import ParseError

_ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(_ROOT / "iterate09"), str(_ROOT)]
from rail_audit import anchors


def require(ok):
    if not ok:
        raise ValueError("unverified contact")


def one(seq):
    item, = seq
    return item


def named(node, path, name):
    return one(v for v in node.findall(path) if v.get("name", "") == name)


def tree(node):
    return [node.tag, sorted(node.attrib.items()), (node.text or "").strip(),
            [tree(child) for child in node]]


def fingerprint(nodes):
    return sha256(json.dumps([tree(n) for n in nodes], separators=(",", ":")).encode()).hexdigest()


def padmap(package):
    pads = {}
    for p in package.findall("smd") + package.findall("pad"):
        require(p.attrib["name"] not in pads)
        pads[p.attrib["name"]] = tree(p)
    return pads


def binding(s, b, p, e, pad):
    ref = p.attrib["name"]
    require(e.attrib["name"] == ref and not re.fullmatch(r"[RC]\d+[A-Za-z]?", ref))
    lib = p.attrib["library"]
    urn = p.get("library_urn")
    left = named(s, ".//schematic/libraries/library", lib)
    right = named(b, ".//board/libraries/library", lib)
    require(e.attrib["library"] == lib and left.get("urn") == right.get("urn") ==
            e.get("library_urn") == urn)
    ds = named(left, "devicesets/deviceset", p.attrib["deviceset"])
    dev = named(ds, "devices/device", p.attrib["device"])
    named(dev, "technologies/technology", p.get("technology", ""))
    package = e.attrib["package"]
    require(dev.attrib["package"] == package)
    a, z = (named(x, "packages/package", package) for x in (left, right))
    pads = padmap(z)
    require(pads == padmap(a) and pad in pads and z.get("urn") == a.get("urn"))
    links = dev.findall("connects/connect")
    link = one(x for x in links if pad in x.attrib["pad"].split())
    g, pin = link.attrib["gate"], link.attrib["pin"]
    require(link.attrib == {"gate": g, "pin": pin, "pad": pad} and not len(link))
    require(one(x for x in links if x.get("gate") == g and x.get("pin") == pin) is link)
    gate = named(ds, "gates/gate", g)
    sym = named(left, "symbols/symbol", gate.attrib["symbol"])
    term = named(sym, "pin", pin)
    require(term.get("direction") == "pwr")
    instance = one(i for i in s.findall(".//sheets/sheet/instances/instance")
                   if i.get("part") == ref and i.get("gate") == g)
    digest = fingerprint([p, e, ds, sym, instance, a, z])
    return g, pin, digest


def _review(pair):
    doc = anchors.parse_pair(pair)
    s, b = doc["sch"], doc["brd"]
    one(s.findall(".//schematic"))
    one(b.findall(".//board"))
    require(s.find(".//modules/module") is None and s.find(".//moduleinst") is None)
    _, _, nets, expected, actual, _ = anchors.connectivity(anchors.electrical_data(doc))
    # An absent explicit pad, including one elsewhere, must not be arbitrated.
    require(expected.keys() <= actual.keys() and all(expected.values()))
    require(len({n.strip().casefold() for n in nets}) == len(nets))
    require(sum(map(len, actual.values())) == len(b.findall(".//contactref")))
    refs = {}
    for (ref, pad), contacts in sorted(actual.items()):
        want = expected.get((ref, pad))
        observed = [name for name, _ in contacts]
        if want and observed == [want]:
            continue
        signal = nets[observed[0]]
        net = signal.attrib["name"]
        require(net.strip() and len(contacts) in (1, 2))
        for name, c in contacts:
            require(name == net and c in signal and not len(c) and not (c.text or "").strip()
                    and c.attrib == {"element": ref, "pad": pad})
        p = named(s, ".//schematic/parts/part", ref)
        e = named(b, ".//board/elements/element", ref)
        gate, pin, stamp = binding(s, b, p, e, pad)
        explicit = [q for q in s.findall(".//pinref") if q.get("part") == ref and
                    q.get("gate") == gate and q.get("pin") == pin]
        if want is None:
            require(net == pin == pad and net in ("AREF", "VUSB", "VBAT") and not explicit)
            require(not any(n.get("name", "").strip().casefold() == net.casefold()
                            for n in s.findall(".//net")))
            require(signal.attrib == {"name": net} and len(signal) == len(contacts) == 1)
            mode = "singleton-label"
        else:
            # Both declarations must be the very same physical pad in one
            # signal. This establishes logical redundancy, not routed copper.
            require(observed == [want, want] and len(explicit) == 1)
            require(explicit[0].attrib == {"part": ref, "gate": gate, "pin": pin})
            require(one(n for n in s.findall(".//sheets/sheet/nets/net")
                        if explicit[0] in n.findall("segment/pinref")).attrib["name"] == want)
            require(re.fullmatch(r"(VCC|GND)(?:@[1-9][0-9]*)?", pin))
            base = pin.split("@")[0]
            require(want == base or (base == "VCC" and want == "AVCC"))
            mode = "duplicate-explicit-supply"
        refs.setdefault(ref, {})[pad] = dict(net=net, gate=gate, pin=pin, mode=mode,
                                               count=len(contacts), binding=stamp)
    return refs or None


def witnesses(pair):
    """A nonempty mapping of every disputed reference to its proved pads or None."""
    try:
        return _review(pair)
    except (ValueError, KeyError, TypeError, AttributeError, LookupError,
            ParseError, RecursionError, OverflowError):
        return None
