"""Optional, preview-only recovery of EAGLE hidden field rotations after advance09 review."""
from pathlib import Path
import argparse
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"09_agent"/"advance09"))
from advance_repair import check, confirm, read, stamp, obj, sha, save
from simulation import declarations, FIELDS, anchors, gate


def rotation(n):
    value = n.get("rot", "R0")
    check(re.fullmatch("M?R(?:0|90|180|270)", value), "unverified angle")
    return value


def align(pair, ref):
    """No values or XY coordinates copied. Every independent anchor must agree."""
    doc = anchors.parse_pair(pair)
    defaults, target = declarations(doc, ref)
    fields = target.findall("attribute")
    check(defaults and set(defaults) <= FIELDS and len(fields) == len(defaults)
          and {x.get("name"): x.get("value") for x in fields} == defaults, "metadata mismatch")
    angle = rotation(target)
    check(angle in ("R90", "R180", "R270"), "unsupported orientation")
    seen, poses = set(), set()
    for e in doc["brd"].findall(".//elements/element"):
        if e is target:
            continue
        for attr in e.findall("attribute"):
            if attr.get("name") not in FIELDS or attr.get("display") != "off":
                continue
            check(rotation(e) == rotation(attr), "inconsistent display rotation")
            seen.add(e.attrib["name"])
            poses.add(rotation(e).lstrip("M"))
    check(len(seen) >= 3 and len(poses) >= 2, "insufficient anchors")
    for field in fields:
        check("rot" not in field.attrib and field.get("display") == "off" and field.get("layer") == "27"
              and all(field.get(key) == target.attrib[key] for key in ("x", "y")), "not a placeholder")
        field.set("rot", angle)
    suggestion = gate.serial(doc)
    test = anchors.parse_pair(suggestion)
    for attr in declarations(test, ref)[1].findall("attribute"):
        check(attr.attrib.pop("rot") == angle, "rotation drift")
    check(gate.serial(test) == pair, "unrelated change")
    return suggestion, dict(reference=ref, rotation=angle, anchorCount=len(seen), fields=sorted(defaults),
                            xyVerified=False, accepted=False)


def preview(review, output, source, assembly, front=None, back=None):
    for directory in (source, review):
        check(not output.exists() and not output.resolve().is_relative_to(directory.resolve()),
              "new, separate output required")
    data, raw = read(source), assembly.read_bytes()
    sides = {k: p.read_bytes() for k, p in (("front", front), ("back", back)) if p}
    confirm(review, data, raw, sides, baseline=False)
    path = review/"C"
    audit = obj(path/"audit.json")
    check(not audit["written"] and audit["simulation"] == "semantic"
          and "unverified hidden text pose" in audit["reasons"], "no hidden-text veto")
    ref, = [x[5:] for x in audit["edits"] if x.startswith("lost:")]
    pair = read(path/"preview")
    suggestion, detail = align(pair, ref)
    output.mkdir()
    check(gate.snapshot(output/"manual-preview", suggestion) == suggestion, "reopen failed")
    confirm(review, data, raw, sides, baseline=False)
    save(output/"review.json", dict(detail, original=stamp(pair), proposed=stamp(suggestion),
                                    bom=sha(raw), holds=audit["reasons"]))
    return detail


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("review", "output", "source", "assembly", "--front", "--back"):
        cli.add_argument(arg, type=Path)
    print(preview(**vars(cli.parse_args())))
