"""Only this grading step, after independent copy verification, can read the reference pairs."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from proof_batch import b, check, digest, sha, obj, save, read, seal, ARMS
from proof_recount import summary
from publish_local import inventory
from fresh_single import classes


from iterate_grade import score as prior_score


def pose_hit(doc, ref, options):
    """Secondary metric for abstained poses only. Never count a hypothesis as an edit."""
    if not ref or not options:
        return False
    sheets = doc["sch"].findall(".//sheets/sheet")
    placement = [e for e in doc["brd"].findall(".//elements/element") if e.get("name") == ref]
    instances = [(i, obj) for i, page in enumerate(sheets, 1)
                 for obj in page.findall("instances/instance") if obj.get("part") == ref]
    if len(instances) != 1 or len(placement) != 1:
        return False
    (page, part), = instances
    element, = placement

    def match(node, position, rotation):
        return (node.get("rot", "R0") == rotation and len(position) == 2 and
                all(abs(float(node.attrib[key])-coord) <= 1e-6 for key, coord in zip(("x","y"),position)))

    return any(o["sheet"] == page and o["package"] == element.get("package") and
               match(element, o["board"], o["placement"]) and
               match(part, o["schematic"], o["symbolRotation"]) for o in options)


def score(folder, gold, view, doc, base, truth, cache):
    item = prior_score(folder, gold, view, doc, base, truth, cache)
    log = obj(folder/"audit.json")
    first, final = log["initial"], log["final"]
    geo = next((ev["geometry"] for ev in log["journal"] if "geometry" in ev), {})
    detail = geo.get("jointEvidence", {})
    options = detail.get("poseAlternatives", [])
    missing = next((t[5:] for t in truth if t.startswith("lost:")), None)
    binding = obj(folder.parent/"assembly.json")
    item.update(
        hypotheses=len(options), poseHit=bool(missing and geo.get("ref") == missing and pose_hit(doc, missing, options)),
        newShape=bool(detail.get("shapeProof")), annotations=len(final.get("annotations", [])),
        population=len(first.get("population", {})), residual=len(final.get("population", {})),
        arbitrated=len(final.get("arbitration", {})), conserved=log.get("conservation"),
        geometryAttempt=bool(geo), geometryStrict=bool(geo.get("strict")),
        normalized=binding["normalized"] != binding["source"])
    return item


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
