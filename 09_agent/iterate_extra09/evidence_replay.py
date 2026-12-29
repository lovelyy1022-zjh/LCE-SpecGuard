"""Post-unseal experiments. Never modifies the primary candidates or their votes."""
from concurrent.futures import ProcessPoolExecutor
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
import argparse
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent/"iterate09"))
from iterate_batch import b, frozen, obj, save, read, check, stamp, digest, sha
from iterate_repair import previous, gate
import rail_audit as rails
from position_scan import fitted, numeric, marked, package
import footprint
import markings


def original_number(mpn, stock, device):
    """A rounded Excel string cannot supply missing digits. Require two complete identifiers."""
    if not re.fullmatch(r"\d{8,18}", device) or not re.fullmatch(r"\d{2,6}-"+device, stock):
        return False
    if not re.fullmatch(r"[1-9][,.]\d{4,12}[Ee][+]?\d{1,2}", mpn):
        return False
    try:
        code = Decimal(mpn.replace(",", "."))
        return code > 0 and Decimal(device).quantize(code) == code
    except InvalidOperation:
        return False


def nominal(doc, r, item, row, part, element):
    proof = row["barriers"]
    if item["dnp"] or set(row["evidence"])-{"mpn","library","bom","catalog"}:
        return
    q = item["q"]
    kind, pkg = r[0], element.get("package", "")
    if (proof == ["BOM conflict"] and item["conflicts"] == ["multiple_mpn"] and
            original_number(item["mpn"], item["supplier"], part.get("deviceset","")) and
            item["package"] == pkg and part.get("deviceset") in item.get("supplier","")):
        q = numeric(item["label"], kind)
        if q and all(v == q for v in row["evidence"].values()):
            return q, "corroborated identifier"
        return
    if not q or item["conflicts"] or any(v != q for v in row["evidence"].values()):
        return
    if not proof or not set(proof) <= {"package", "BOM MPN conflict"}:
        return
    if "package" in proof and not footprint.compatible(doc, r, item):
        return
    if "BOM MPN conflict" in proof:
        record = fitted.catalog().get(fitted.prev.normal(item.get("mpn","")))
        if not record or record[1] != kind or float(record[3]) != q or not footprint.chip(doc, r, record[2]):
            return
    return q, "physical package"


def proof(pair, raw, edits):
    doc = rails.anchors.parse_pair(pair)
    bill = rails.load(raw)
    state = rails.audit(pair, bill)
    p, e, _, expected, actual, _ = rails.anchors.connectivity(rails.anchors.electrical_data(doc))
    changed = {k.split(":")[1].split(".")[0] for k in edits}
    verified, updates = {}, {}
    for r, row in state["rows"].items():
        if r in changed or r not in bill or r not in p or r not in e:
            continue
        if row["state"] not in ("conflict", "unreadable", "unknown"):
            continue
        item = bill[r]
        pads = {pad: net for (r0,pad),net in expected.items() if r0 == r and net}
        if (item["dnp"] or r in state["bad"] or len(pads) != 2 or len(set(pads.values())) != 2
                or any([n for n,_ in actual.get((r,k),[])] != [v] for k,v in pads.items())):
            continue
        justified = nominal(doc, r, item, row, p[r], e[r])
        if justified:
            q, why = justified
            x, y = p[r].get("value",""), e[r].get("value","")
            left, right = numeric(x, r[0]), numeric(y, r[0])
            if left is None or right is None:
                continue
            if left == right == q:
                verified[r] = why
            elif left == right and q > 0:
                target = marked(Fraction(str(q)),r[0])
                if numeric(target,r[0]) == q:
                    updates["common:"+r] = target
            elif left == q:
                updates["value:"+r] = x
            continue
        if (row["barriers"] or item["conflicts"] or not item["package"] or
                not package(item["package"], e[r].get("package", ""))):
            continue
        code = item.get("mpn", "")
        if (re.fullmatch(r"(?=[A-Z0-9]*[A-Z])(?=[A-Z0-9]*\d)[A-Z0-9]{9,28}", code)
                and code == item["label"] == p[r].get("deviceset") == p[r].get("value") == e[r].get("value")):
            verified[r] = "exact ordering code"
        elif markings.unchanged(doc, r, item):
            verified[r] = "literal marking"
    return state, verified, updates


def run_case(task):
    root, out, key, trial, contract, locked = task
    arm = root/"trials"/key/"C"
    check(digest(arm/"audit.json") == locked, "unverified earlier decision")
    report = obj(arm/"audit.json")
    before = read(arm/"preview") if report["preview"] else read(root/"inbox"/key)
    raw = (root/"production"/trial["board"]/"bom").read_bytes()
    check(sha(raw) == contract["assembly"] and stamp(before) == report["files"], "wrong input")
    state = report["final"]
    result = dict(values=[], further=False, checks=0)
    relevant = {"unreadable", "unknown", "conflict"}
    if not relevant.intersection(report["reasons"]):
        return result
    state, verified, actions = proof(before, raw, report["edits"])
    check(state == report["final"], "earlier scan not reproducible")
    after = before
    if actions:
        after, status = previous.modify(out/"previews"/key, before, actions)
        check(status["kept"], "correction not reversible")
        post, supported, residual = proof(after, raw, report["edits"])
        check(not residual and set(verified) <= set(supported) and
              all(s.split(":")[1] in supported for s in actions), "ambiguous secondary data")
        result.update(values=sorted(actions), preview=stamp(after))
        state, verified = post, supported
    result["checks"] = len(verified)
    # Only an unchanged verified row can lift a hold. New edits above stay preview-only.
    if (verified and not actions and report["preview"] and not report["written"] and
            set(report["reasons"]) <= relevant and not state["bad"] and not state["alerts"] and
            all(r in verified or row["state"] in ("other","matched","dnp","absent")
                for r,row in state["rows"].items())):
        saved = gate.snapshot(out/"further"/key, before)
        check(saved == before and proof(saved, raw, report["edits"]) == (state, verified, {}), "copy drift")
        result["further"] = True
    return result


def revision():
    return {n.name:digest(n) for n in HERE.glob("*.py") if not n.name.startswith("test_")}


def run(root, out, workers):
    f = frozen(root)
    lock = obj(root/"locked.json")
    check(lock["inputs"] == digest(root/"freeze.json"), "freeze changed")
    code = revision()
    out.mkdir(parents=True)
    for child in ("previews","further"):
        (out/child).mkdir()
    keys = sorted(f["jobs"])
    tasks = [(root,out,k,j,f["contracts"][j["board"]],lock["votes"][k]["C"])
             for k in keys for j in (f["jobs"][k],)]
    with ProcessPoolExecutor(max_workers=workers) as pool:
        decisions = dict(zip(keys,pool.map(run_case,tasks),strict=True))
    check(code == revision(), "rule drift")
    save(out/"decisions.json",dict(rows=decisions, code=code, lock=digest(root/"locked.json")))
    print("sealed",len(decisions),flush=True)


def recount(root,out):
    from publish_local import inventory, matches
    original = obj(root/"report.json")
    votes = obj(out/"decisions.json")
    check(votes["code"] == revision() and votes["lock"] == original["lock"], "wrong replay")
    f = frozen(root)
    path = root/"truth"/"manifest.json"
    check(sha(path.read_bytes()) == f["seal"], "reference changed")
    truth = obj(path)
    results = []
    for row in original["rows"]:
        key, arm = row["id"], row["C"]
        vote = votes["rows"][key]
        if not vote["further"] and not vote["values"]:
            continue
        extra, proposed = [], vote["values"]
        if proposed:
            changed = read(out/"previews"/key)
            check(stamp(changed)==vote["preview"], "preview drift")
            origin = truth["cases"][key]["origin"]
            reference = b._seal_read(root/"truth"/"originals"/origin, truth["originals"][origin])
            before, after = inventory(b._parse(reference)), inventory(b._parse(changed))
            extra = [t for t in proposed if t in row["truth"] and t not in arm["hits"] and matches(before,after,t)]
        if vote["further"]:
            check(read(out/"further"/key)==read(root/"trials"/key/"C"/"preview"), "changed preview")
        results.append(dict(id=key,board=row["board"],group=row["group"],checks=vote["checks"],
                            proposed=proposed, hits=extra, additional=vote["further"],
                            correct=vote["further"] and arm["correct"]))
    data = dict(postStudy=True,production=False,lock=original["lock"],revision=revision(),
                decisions=digest(out/"decisions.json"),changes=results)
    if not (out/"summary.json").exists():
        save(out/"summary.json",data)
    check(data == obj(out/"summary.json"), "wrong score")
    from collections import Counter
    for group in ("main","residual"):
        print(group,Counter((r["board"],r["additional"],r["correct"],len(r["proposed"]),len(r["hits"]))
                            for r in results if r["group"]==group))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root",type=Path)
    cli.add_argument("out",type=Path)
    cli.add_argument("--workers",type=int,choices=range(1,9),default=6)
    cli.add_argument("--recount",action="store_true")
    args=cli.parse_args()
    if not args.recount:
        run(args.root,args.out,args.workers)
    recount(args.root,args.out)
