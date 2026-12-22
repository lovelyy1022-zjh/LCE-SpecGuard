"""Exploratory replay only. No recovery credit in the locked primary trial."""
import sys
from pathlib import Path
from preview import propose, models, electrical_data, parse_pair, connectivity, number
from residual import geometry, pose, xy
from bench import read_pair, save, read, fingerprint, digest, pack, manifest, remove, serial, check


def physical(data, ref):
    doc = electrical_data(parse_pair(data))
    parts, elems, _, wanted, *_ = connectivity(doc)
    sym, = (s for s in doc["sch"].findall(".//instances/instance") if s.get("part") == ref)
    part, foot = parts[ref], elems[ref]
    links = geometry(doc, part, sym, foot)
    check(len(links) == 2, "physical terminals")
    endpoints = sorted((wanted[ref,pad],pose(ds,sym,xy(sym)),pose(dt,foot,xy(foot)))
                       for pin,pad,ds,dt in links)
    return (ref[0],number(part.get("value")),part.get("deviceset"),part.get("device"),
            foot.get("package"),xy(sym),xy(foot),endpoints)


def run(root):
    original = read(root/"results.json")
    check(digest(pack(manifest(root/"predictions"))) == original["predictions"]["sha"], "output drift")
    check(digest(pack(manifest(root/"inputs"))) == original["seal"]["inputs"], "input drift")
    check(digest((root/"labels.json").read_bytes()) == original["seal"]["labels"], "label drift")
    check(digest(pack(manifest(root/"sources"))) == original["seal"]["sources"], "project drift")
    folder = root/"previews"
    folder.mkdir()
    cards = models(root/"models")
    generated = {}
    total = 0
    eligible = 0
    for path in sorted((root/"inputs").iterdir()):
        total += 1
        report = read(root/"predictions"/"candidate"/path.name/"report.json")
        if not report.get("slots"):
            continue
        eligible += 1
        candidate = propose(read_pair(path), cards, folder/path.name)
        if candidate:
            generated[path.name] = candidate["provisional"]
    save(folder/"ids.json", generated)
    output = dict(all=total, withSlots=eligible, drafts=len(generated), matches=0, nonArrayMatches=0,
                  cleanWrites=0, previewHash=digest(pack(manifest(folder))))
    labels = read(root/"labels.json")
    for key, ref in generated.items():
        x = labels[key]
        if not x["sites"]:
            output["cleanWrites"] += 1
        if x["kind"] not in ("lostR", "lostC"):
            continue
        gold = {k:(root/"sources"/("p"+str(x["board"])+"."+k)).read_bytes() for k in ("sch","brd")}
        saved = read_pair(folder/key)
        target = x["sites"][0].split(":")[1]
        if physical(gold, target) != physical(saved, ref):
            continue
        doc = parse_pair(saved)
        remove(doc, ref)
        if fingerprint(serial(doc)) == fingerprint(read_pair(root/"inputs"/key)):
            output["matches"] += 1
            output["nonArrayMatches"] += int(x["unique"])
    save(root/"exploratory.json", output)
    print(output)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
