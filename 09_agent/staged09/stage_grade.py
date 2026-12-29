"""Only this grading step, after independent copy verification, can read the reference pairs."""
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from staged_batch import b, check, digest, sha, obj, save, read, seal, ARMS
from stage_recount import summary
from grade_new import verdict
from publish_sites import part
from publish_local import inventory, matches
from fresh_single import classes


def score(folder, reference, view, document, base, truth, cache):
    log = obj(folder/"audit.json")
    status = log["initial"]["rows"]
    covered = any(t.startswith("common:") and "bom" in status[t[7:]]["evidence"] for t in truth)
    missing = next((t[5:] for t in truth if t.startswith("lost:")), None)
    proposed = log["offered"]
    preview = folder/"preview"
    key = tuple(sorted(log["files"].items()))
    if key not in cache:
        result = verdict(preview, reference, view, truth, proposed)
        edited = b._parse(read(preview)) if proposed else None
        gap = part(document, edited, missing) if missing and proposed else {}
        cache[key] = result, gap, inventory(edited) if proposed else None
    result, gap, current = cache[key]
    release = log["written"]
    if release:
        check(read(folder/"accepted") == read(preview), "release drift")
    hits = [t for t in log["edits"] if t in truth and
            (gap.get("both") if t.startswith("lost:") else matches(base, current, t))]
    common = sum(t.startswith("common:") for t in hits)
    geometry = next((t["geometry"] for t in log["journal"] if "geometry" in t), {})
    good = bool(truth and proposed and result["ok"])
    return dict(sites=log["sites"], edits=log["edits"], hits=hits, reasons=log["reasons"],
                preview=proposed, offered=proposed, previewOK=result["ok"], strict=result["strict"],
                written=release, correct=good, ok=bool(good and release), covered=covered,
                commonPreview=common, commonWritten=common if release else 0,
                usedPlacement=bool(geometry.get("usedPlacement")),
                unusedModel=bool(geometry.get("unusedModel")),
                rebuilt=any(s.startswith("lost:") for s in hits), gap=gap,
                geometryReason=geometry.get("reason"), coverage=log["coverage"],
                missingProcurement=len(result.get("unknown", [])))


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
        results.append(dict(arms, id=k, truth=truth, board=r["board"], kind=r["kind"], group=r["group"],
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
