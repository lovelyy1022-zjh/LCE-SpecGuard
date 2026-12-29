"""Only this grading step, after independent copy verification, can read the reference pairs."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from iterate_batch import b, check, digest, sha, obj, save, read, seal, ARMS
from iterate_recount import summary
from publish_local import inventory
from fresh_single import classes


from stage_grade import score as signature
from reblind09 import equivalence as eq


def normalized(gold, candidate, truth):
    """Secondary endpoint. Ignore only x/y of matching hidden technology display text on restored parts."""
    lost = [s[5:] for s in truth if s.startswith("lost:")]
    if not lost:
        return False
    diagrams = b._parse(gold), b._parse(candidate)
    normalized_fields = 0
    for ref in lost:
        attrs = []
        for d in diagrams:
            matches = [n for n in d["brd"].findall(".//elements/element") if n.get("name") == ref]
            if len(matches) != 1:
                return False
            current = {}
            for n in matches[0].findall("attribute"):
                field = n.get("name")
                if field not in ("SPICEMODEL", "SPICEPREFIX", "POPULARITY"):
                    continue
                if (field in current or n.get("display") != "off" or not n.get("value")
                        or not all(c in n.attrib for c in ("x", "y"))):
                    return False
                n.set("x", "0")
                n.set("y", "0")
                current[field] = n.attrib
            attrs.append(current)
        if attrs[0] != attrs[1]:
            return False
        normalized_fields += len(attrs[0])
    return bool(normalized_fields and eq.assess(*(b._serialize(d) for d in diagrams), truth)["equivalent"])


def score(folder, gold, view, doc, base, truth, cache):
    outcome = signature(folder, gold, view, doc, base, truth, cache)
    log = obj(folder/"audit.json")
    geometry = next((ev["geometry"] for ev in log["journal"] if "geometry" in ev), {})
    secondary = outcome["correct"]
    if outcome["preview"] and not secondary and log.get("simulation") == "semantic":
        secondary = normalized(gold, read(folder/"preview"), truth)
    outcome.update(functional=secondary, literal=len(log["final"].get("literal", {})),
                   simulation=log.get("simulation", "legacy"), calibration=log.get("calibration", "legacy"),
                   powerPins=len(log["final"].get("implicit", [])),
                   variableLibrary=sum("variableLibrary" in row for row in log["final"]["rows"].values()),
                   steps=len(log["journal"]), failed=sum(not event["kept"] for event in log["journal"]),
                   sheet=geometry.get("sheet"), sheetCount=geometry.get("sheetCount"))
    return outcome


def board(args):
    root, cases, files = args
    origin = cases[0]["origin"]
    gold = b._seal_read(root/"truth"/"originals"/origin, files)
    doc = b._parse(gold)
    base, view, labels = inventory(doc), b._view(doc)[0], classes(doc)
    results = []
    for r in cases:
        k, truth = r["id"], r["sites"]
        cache = {}
        arms = {a: score(root/"trials"/k/a, gold, view, doc, base, truth, cache) for a in ARMS}
        lost = next((s[5:] for s in truth if s.startswith("lost:")), None)
        flags = labels.get(lost, {})
        results.append(dict(arms, id=k, truth=truth, sheets=len(doc["sch"].findall(".//sheets/sheet")),
                            board=r["board"], kind=r["kind"], group=r["group"],
                            commonFault=any(t.startswith("common:") for t in truth),
                            templateFree=bool(flags.get("templateFree")), through=bool(flags.get("through")),
                            freeThrough=bool(flags.get("freeThrough")), noPeer=bool(flags.get("noPeer")),
                            nonRepeatThrough=bool(flags.get("through") and flags.get("noPeer"))))
    return results


def grade(root, workers):
    inputs = seal(root, workers)
    key = digest(root/"locked.json")
    path = root/"truth"/"manifest.json"
    check(sha(path.read_bytes()) == inputs["seal"], "reference seal")
    manifest = obj(path)
    check(manifest["cases"].keys() == inputs["jobs"].keys(), "label inventory")
    groups = defaultdict(list)
    for k, r in manifest["cases"].items():
        check(inputs["jobs"][k] == dict(board=r["board"], files=r["files"]), "routing drift")
        groups[r["origin"]].append(dict(r, id=k))
    tasks = [(root, items, manifest["originals"][oid]) for oid, items in groups.items()]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        rows = sorted(sum(pool.map(board, tasks), []), key=lambda r: r["id"])
    stats = summary(rows)
    check(inputs == seal(root, workers) and key == digest(root/"locked.json"), "outputs changed")
    report = dict(rows=rows, summary=stats, lock=key, freeze=digest(root/"freeze.json"),
                  revision=inputs["code"], labels=inputs["seal"], seed=inputs["seed"],
                  contracts=inputs["contracts"], modelCalls=0)
    output = root/"report.json"
    if not output.exists():
        save(output, report)
    check(obj(output) == report, "independent score drift")
    print("verified", digest(output))
    print(stats["main"]["C"])
