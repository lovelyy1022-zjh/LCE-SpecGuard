"""Post-unseal diagnosis only. Never exports changed drawings or influences the frozen score."""
from pathlib import Path
from collections import Counter
from copy import deepcopy
from itertools import combinations
import json
import sys
from hashlib import sha256

import argparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reblind09 import equivalence as eq
from field09 import blind as b


def digest(path):
    return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def load(path):
    return json.loads(path.read_bytes())


def site(doc, ref):
    return eq._site(doc, b._objects(doc), ref)


def isolate(gold, before, copy, ref, truth):
    """One isolated mutation per trial. Copies are discarded after scoring."""
    orig = site(before, ref)
    post = site(b._parse(copy), ref)
    assert eq._nonpolar(orig) and eq._nonpolar(post)
    assert orig["value"] == post["value"] and orig["ends"].keys() == post["ends"].keys()
    for tag in ("instance", "element"):
        assert eq._xy(orig[tag]) == eq._xy(post[tag])
    for k, ep in orig["ends"].items():
        for i in (2, 3):
            assert eq.dist(ep[i], post["ends"][k][i]) < 1e-8
    mirrored = eq._rotation(orig["instance"])[0] != eq._rotation(post["instance"])[0]
    fields = []
    accepted = []
    if mirrored:
        # Change only the *schematic instance rot* string. The copied PCB
        # never changes. Distinguish literal MR toggle and half-turn.
        fields = ["none", "half", "mirror", "mirror+half"]
        mirrored_now, angle = eq._rotation(post["instance"])
        for name in fields:
            candidate = b._parse(copy)
            flip = mirrored_now ^ ("mirror" in name)
            turn = int((angle + (180 if "half" in name else 0)) % 360)
            rotation = ("M" if flip else "") + "R" + str(turn)
            site(candidate, ref)["instance"].set("rot", rotation)
            edited = dict(copy, sch=b._serialize(candidate)["sch"])
            if eq.assess(gold, edited, truth)["equivalent"]:
                accepted.append(name)
        assert len(accepted) == 1 and "mirror" in accepted[0], accepted
        return "schematic rot", fields, accepted
    else:
        # Restore all eight subsets of the three omitted DIGIKEY attributes.
        tags = ("part", "instance", "element")
        for m in range(4):
            for subset in combinations(tags, m):
                candidate = b._parse(copy)
                edited = site(candidate, ref)
                fields.append("+".join(subset) or "none")
                for tag in subset:
                    attr, = [v for v in orig[tag].findall("attribute") if v.get("name") == "DIGIKEY"]
                    assert not any(v.get("name") == "DIGIKEY" for v in edited[tag].findall("attribute"))
                    edited[tag].append(deepcopy(attr))
                if eq.assess(gold, b._serialize(candidate), truth)["equivalent"]:
                    accepted.append(fields[-1])
        assert accepted == ["part+instance+element"], accepted
        return "DIGIKEY", fields, accepted


def main(R, destination):
    if not __debug__:
        raise ValueError("assertions required for this replay")
    report = load(R/"report.json")
    lock = load(R/"locked.json")
    manifest = load(R/"truth"/"manifest.json")
    assert digest(R/"locked.json") == report["lock"]
    assert sha256((R/"truth"/"manifest.json").read_bytes()).hexdigest() == report["labels"]
    checks, wrong, summaries = [], Counter(), Counter()
    for row in report["rows"]:
        key = row["id"]
        out = R/"trials"/key/"C"
        assert digest(out/"audit.json") == lock["votes"][key]["C"]
        audit = load(out/"audit.json")
        assert audit["written"] == row["C"]["written"] and audit["edits"] == row["C"]["edits"]
        if not audit["written"]:
            continue
        lost = [e[5:] for e in audit["edits"] if e.startswith("lost:")]
        allow = not lost
        if lost:
            geo, = [st["geometry"] for st in audit["journal"] if "geometry" in st]
            allow = geo.get("orientations") == 1
        summaries[(row["group"], "keep" if allow else "hold", row["C"]["ok"])] += 1
        if row["C"]["ok"]:
            assert allow
            continue
        assert not allow
        ref, = lost
        origin = manifest["cases"][key]["origin"]
        gold = b._seal_read(R/"truth"/"originals"/origin, manifest["originals"][origin])
        copy = b._seal_read(out/"accepted", audit["files"])
        assert copy == b._seal_read(out/"preview", audit["files"])
        truth = manifest["cases"][key]["sites"]
        assert row["truth"] == truth
        frozen = eq.assess(gold, copy, truth)
        assert not frozen["equivalent"]
        reason, fields, accepted = isolate(gold, b._parse(gold), copy, ref, truth)
        wrong[(row["group"], row["board"], accepted[0])] += 1
        checks.append(dict(id=key, group=row["group"], board=row["board"], kind=row["kind"], ref=ref,
                           diagnostic=reason, original=frozen["reason"], tried=fields, restored=accepted))
    print("counterfactual only", wrong)
    print("orientation veto", summaries)
    print("mutations", sum(len(r["tried"]) for r in checks))
    data = dict(labels=report["labels"], lock=report["lock"], script=digest(Path(__file__)), checks=checks)
    if not destination.exists():
        with destination.open("x", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    assert data == load(destination)


if __name__ == "__main__":
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("root", type=Path)
    p.add_argument("out", type=Path)
    args = p.parse_args()
    main(args.root, args.out)
