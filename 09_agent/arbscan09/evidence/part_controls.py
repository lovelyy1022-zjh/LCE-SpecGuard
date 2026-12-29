"""Safety controls on the disclosed development design only."""
import argparse
from pathlib import Path
from xml.etree import ElementTree as ET

import part_evidence as engine
from part_trial import sources, patch, dump, require


def changed(pair, ref, mode):
    raw = {k: ET.fromstring(v) for k, v in pair.items()}
    sch, brd = raw["sch"].find(f".//parts/part[@name='{ref}']"), raw["brd"].find(f".//elements/element[@name='{ref}']")
    if mode == "alternate":
        ET.SubElement(sch, "attribute", {"name": "MPN_2", "value": "OTHER-SKU"})
    elif mode == "vendor":
        ET.SubElement(sch, "attribute", {"name": "MF", "value": "OTHER-MAKER"})
    elif mode == "one-code":
        brd.remove(brd.find("attribute[@name='MPN']"))
    elif mode == "package":
        brd.find("attribute[@name='PACKAGE']").set("value", "0402")
    elif mode == "not-fitted":
        ET.SubElement(sch, "attribute", {"name": "DNP", "value": "yes"})
    elif mode == "pads":
        package = raw["brd"].find(f".//library[@name='{brd.get('library')}']/packages/package[@name='{brd.get('package')}']")
        package.find("smd").set("dx", "10")
    elif mode == "conflicting":
        brd.find("attribute[@name='MPN']").set("value", "OTHER-SKU")
    elif mode == "stale-both":
        # Change both mirrored order fields on a clean copy, keeping the real value.
        for item in (sch, brd):
            item.find("attribute[@name='MPN']").set("value", "ERJ-3EKF2200V")
    else:
        raise ValueError(mode)
    return {k: ET.tostring(v, encoding="utf-8") for k, v in raw.items()}


def exercise(original):
    require(not engine.recover(original), "unexpected clean edit")
    rows = engine.inspect(original)
    stats = {}
    for mode in ["alternate", "vendor", "one-code", "package", "not-fitted", "pads",
                 "conflicting", "stale-both"]:
        tests, claims = 0, 0
        for ref in sorted(rows):
            pair = original
            if mode == "stale-both":
                if not ref.startswith("R"):
                    continue
            else:
                pair = patch(pair, {ref: "33k" if ref[0] == "R" else "33p"})
            claims += bool(engine.recover(changed(pair, ref, mode)))
            tests += 1
        stats[mode] = dict(tests=tests, proposals=claims)
    return stats


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    project, pair = next(sources(args.root))
    require(project == "GaloisInc", "development only")
    results = exercise(pair)
    print(results)
    dump(args.output, results)
