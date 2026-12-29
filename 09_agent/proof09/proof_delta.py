"""Counter-check the complete XML delta directly from the two pairs, without the planner."""
from xml.etree import ElementTree as xml


def require(ok):
    if not ok:
        raise ValueError("unaccounted change")


def unique(root, path, key, value):
    item, = (node for node in root.findall(path) if node.get(key) == value)
    return item


def remove(root, path, tag, attrs, n):
    hits = [(parent, node) for parent in root.findall(path) for node in parent.findall(tag)
            if all(node.get(k) == v for k, v in attrs.items())]
    require(len(hits) == n)
    for parent, node in hits:
        parent.remove(node)


def undo_missing(sch, brd, r):
    """Re-derive the two-net bijection including the exact gate-to-terminal mapping."""
    p = unique(sch, ".//parts/part", "name", r)
    e = unique(brd, ".//elements/element", "name", r)
    inst = unique(sch, ".//instances/instance", "part", r)
    require(p.get("library") == e.get("library") and p.get("value") == e.get("value"))
    library = unique(sch, ".//schematic/libraries/library", "name", p.attrib["library"])
    devices = unique(library, "devicesets/deviceset", "name", p.attrib["deviceset"])
    model, = [d for d in devices.findall("devices/device") if d.get("name","") == p.get("device","")]
    require(model.attrib["package"] == e.attrib["package"])
    links = model.findall("connects/connect")
    pins = [(n.attrib["name"], a) for n in sch.findall(".//nets/net")
            for a in n.findall("segment/pinref") if a.get("part") == r]
    pads = [(n.attrib["name"], c.attrib["pad"]) for n in brd.findall(".//signals/signal")
            for c in n.findall("contactref") if c.get("element") == r]
    require(len(pins) == len(pads) == len(links) == 2)
    require(len(set(dict(pads).values())) == 2)
    logical = {(a.attrib["gate"], a.attrib["pin"]): n for n, a in pins}
    require(len(logical) == 2 and all(k == inst.attrib["gate"] for k, _ in logical))
    require(sorted((logical[c.attrib["gate"], c.attrib["pin"]], c.attrib["pad"])
                   for c in links) == sorted(pads))
    remove(sch, ".//parts", "part", {"name": r}, 1)
    remove(sch, ".//instances", "instance", {"part": r}, 1)
    remove(sch, ".//nets/net/segment", "pinref", {"part": r}, 2)
    remove(brd, ".//elements", "element", {"name": r}, 1)
    remove(brd, ".//signals/signal", "contactref", {"element": r}, 2)


def conserved(start, end, edits):
    """Restore only selected attributes and remove selected insertions. Compare all pages."""
    if not edits:
        return start == end
    try:
        require(len(set(edits)) == len(edits))
        source, result = [{ext: xml.fromstring(pair[ext]) for ext in ("sch","brd")} for pair in (start,end)]
        for key in reversed(edits):
            kind, value = key.split(":", 1)
            if kind == "lost":
                undo_missing(result["sch"], result["brd"], value)
            elif kind == "open":
                r, pad = value.split(".")
                remove(result["brd"], ".//signals/signal", "contactref", {"element":r,"pad":pad}, 1)
            else:
                require(kind in ("value","common"))
                for ext, path in (("sch",".//parts/part"), ("brd",".//elements/element")):
                    before, after = (unique(t[ext], path, "name", value) for t in (source, result))
                    if kind == "common" or ext == "brd":
                        require(before.get("value") != after.get("value"))
                        after.set("value", before.attrib["value"])
        return all(xml.tostring(source[k]) == xml.tostring(result[k]) for k in source)
    except (ValueError, TypeError, KeyError, xml.ParseError, AttributeError, RecursionError):
        return False
