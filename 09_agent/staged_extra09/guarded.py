"""Additional post-unseal metadata gate. Never change the frozen score or project originals."""
import argparse
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"staged09"))
from staged_repair import review, gate, read, save, obj, check, stamp
from position_scan import anchors


def unresolved(pair, edits):
    """Instance-specific simulation options may have overridden the device's default."""
    missing = [x[5:] for x in edits if x.startswith("lost:")]
    if not missing:
        return []
    doc = anchors.parse_pair(pair)
    sch = doc["sch"]
    issues = set()
    for ref in missing:
        (p,) = [x for x in sch.findall(".//parts/part") if x.get("name") == ref]
        (e,) = [x for x in doc["brd"].findall(".//elements/element") if x.get("name") == ref]
        models = [device for lib in sch.findall(".//schematic/libraries/library")
                  if lib.get("name") == p.get("library") and
                  (not p.get("library_urn") or lib.get("urn") == p.get("library_urn"))
                  for ds in lib.findall("devicesets/deviceset") if ds.get("name") == p.get("deviceset")
                  for device in ds.findall("devices/device") if device.get("name", "") == p.get("device", "")]
        if len(models) != 1 or models[0].get("package") != e.get("package"):
            issues.add(ref+":library")
            continue
        for node in models[0].findall("technologies/technology/attribute"):
            field = node.get("name", "").upper()
            if field.startswith("SPICE"):
                # Neither a guessed display position nor a copied default certifies an instance.
                issues.add(ref+":simulation metadata")
    return sorted(issues)


def inspect(source, assembly, destination, binding, front=None, back=None):
    check(not destination.resolve().is_relative_to(source.resolve()), "separate destination required")
    destination.mkdir()
    folder = destination/"experiment"
    result = review(source, assembly, folder, obj(binding), front, back)
    log = obj(folder/"audit.json")
    result["additionalHolds"] = []
    result["verifiedCopy"] = False
    if result["sandboxAccepted"]:
        pair = read(folder/"accepted")
        check(stamp(pair) == log["files"], "accepted copy drift")
        result["additionalHolds"] = unresolved(pair, log["edits"])
        if not result["additionalHolds"]:
            gate.snapshot(destination/"review-copy", pair)
            result["verifiedCopy"] = True
    save(destination/"status.json", result)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False)
    for name in ("source", "assembly", "destination", "binding"):
        p.add_argument(name, type=Path)
    for name in ("--front", "--back"):
        p.add_argument(name, type=Path)
    print(inspect(**vars(p.parse_args())))
