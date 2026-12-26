"""Post-trial rail review. Never selects a replacement or modifies a board."""
from pathlib import Path
import argparse
import math
import re
import loadspice as sp


def rails(facts):
    for ids, pins in sp._devices(facts):
        if not any(re.match(r"^(VREG|LDO|AP2112|MIC5225|TLV7)", s) for s in ids):
            continue
        def match(*names):
            nets = {n for k,n in pins if k in names}
            return next(iter(nets)) if len(nets) == 1 else None
        i, o, g = match("IN","VIN"), match("OUT","VOUT"), match("GND","VSS")
        if i and o and g and sp._ground(g) and len({i,o,g}) == 3:
            yield i, o, g, ids, match("EN","ENABLE")


def cross_rail(facts, parts, sites, trials):
    """Flag unsupported common edits based on peers across a regulator boundary."""
    flagged = []
    for t in trials:
        ref, x = t["ref"], t["chosen"]
        if (not x or "common:"+ref not in sites or t["missing"] or not ref.startswith("C")
                or t["source"] == "fixed" or ref not in parts):
            continue
        row = parts[ref]
        actual = sp.quantity(row["sch"],"C")
        if not actual or actual != sp.quantity(row["pcb"],"C"):
            flagged.append(ref)
            continue
        pair = set(sp._pair(row) or ())
        opposite = []
        for a,b,g,_,_ in rails(facts):
            if pair in ({a,g},{b,g}):
                opposite.append({g,b if a in pair else a})
        matches = [set(nets) for k,nets,v in sp._others(parts, ref)
                   if k == "C" and v and math.isclose(v,x,rel_tol=1e-8)]
        if pair not in matches and any(m in opposite for m in matches):
            flagged.append(ref)
    return sorted(set(flagged))


def output_condition(facts, parts, ref):
    """MIC5225-3.3, explicit output and enabled input. Never assume VIN from a name."""
    row = parts[ref]
    if row["kind"] != "C":
        return
    pair = set(sp._pair(row) or ())
    matches = [(i,o,g,ids,en) for i,o,g,ids,en in rails(facts) if pair == {o,g}]
    if len(matches) != 1:
        return
    i,o,g,ids,en = matches[0]
    if "MIC5225-3.3" not in ids or sp._voltage(o) != 3.3 or en != i or sp._voltage(i) != 5:
        return
    parallel = []
    for name,p in parts.items():
        if name == ref or p["kind"] != "C" or {n for n,_ in p["pads"].values()} != pair:
            continue
        q = sp.quantity(p["sch"],"C")
        if not sp._pair(p) or not q or q <= 0 or q != sp.quantity(p["pcb"],"C"):
            return
        parallel.append(float(q)*1e-12)
    return dict(mode="hold_current", railV=3.3, inputV=5, currentA=.15, parallelF=sum(parallel),
                minTotalF=1e-6, overviewF=2.2e-6, source="Microchip DS20006683 pp1,9 section 4.3",
                assumptions=["rated load stress after supply isolation", "ideal parallel capacitors",
                             "no ESR, loop or thermal model", "nominal values only"])


def simulate(c, folder):
    values = [1e-7,1e-6,2.2e-6,4.7e-6,1e-5]
    netlist, rows = sp._deck(c, values)
    counts = dict(runs=0,cacheHits=0)
    keys = ["hold_s"+str(i) for i in range(len(rows))]
    result = sp.sc._measure(Path(folder),netlist,keys,counts,{})
    for key,row in zip(keys,rows):
        if not math.isclose(result[key],row["analytic"]["hold_s"],rel_tol=.001):
            raise ValueError("SPICE and capacitor law disagree")
        row["hold_s"] = result[key]
        row["atOverviewOrAbove"] = row["value"]+c["parallelF"] >= c["overviewF"]*(1-1e-12)
    return dict(condition=c, measurements=rows, reviewRequired=True)


def replay(root, output, cache):
    from paired import verify, obj, final_snapshot, check
    from cohort import b, sha, save, analyze, read
    from opscore import verify_report
    verify(root)
    check(obj(root/"sealed.json") == final_snapshot(root), "decision drift")
    report = obj(root/"results.json")
    verify_report(report)
    seal = sha((root/"sealed.json").read_bytes())
    check(report["seal"] == seal and not output.exists(), "seal or destination")
    raw = (root/"truth"/"manifest.json").read_bytes()
    check(sha(raw) == obj(root/"freeze.json")["seal"], "labels")
    manifest = obj(root/"truth"/"manifest.json")
    by_origin = {v["origin"]:v["board"] for v in manifest["cases"].values()}
    cache.mkdir(parents=True)
    conditions, flagged = [], []
    for origin,files in manifest["originals"].items():
        frozen = b._seal_read(root/"truth"/"originals"/origin, files)
        facts,parts,_ = analyze(frozen)
        for ref in sorted(parts):
            c = output_condition(facts,parts,ref)
            if c:
                conditions.append(dict(board=by_origin[origin],ref=ref,**simulate(c,cache)))
    for r in report["rows"]:
        if r["group"] != "main" or not r["final"]["written"]:
            continue
        facts,parts,_ = analyze(read(root/"inbox"/r["id"]))
        refs = cross_rail(facts,parts,r["new"],r["trials"])
        if refs:
            flagged.append(dict(id=r["id"],refs=refs,good=r["final"]["ok"],normal=not r["truth"]))
    save(output,dict(seal=seal,postHoc=True,conditions=conditions,flagged=flagged))
    print("post hoc",len(conditions),"flagged",len(flagged),"equivalent",sum(x["good"] for x in flagged),
          "normal",sum(x["normal"] for x in flagged))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for k in ("root","output","cache"):
        cli.add_argument(k,type=Path)
    ns = cli.parse_args()
    replay(ns.root,ns.output,ns.cache)
