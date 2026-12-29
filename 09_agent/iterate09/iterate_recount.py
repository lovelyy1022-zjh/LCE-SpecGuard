"""Recompute public metrics without any EDA, source boards, BOMs, credentials or models."""
from collections import Counter, defaultdict
from pathlib import Path
import json
import sys

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE.parent/"oneside09"))
from recount_single import require, PLAN, NORMAL, outcomes, FLAGS, strings

ARMS = ("A", "B", "C")


def validate(rows):
    require(len(rows) == len({x["id"] for x in rows}) == 288, "case inventory")
    counts = defaultdict(lambda: defaultdict(Counter))
    single, triple, flags = Counter(), Counter(), {}
    for row in rows:
        board, group, kind, truth = (row[k] for k in ("board", "group", "kind", "truth"))
        counts[board][group][kind] += 1
        strings(truth, "truth")
        kinds = [t.split(":", 1)[0] for t in truth]
        require(sorted(kinds) == sorted([] if kind in NORMAL else kind.split("-")), "type drift")
        require(all(type(row[k]) is bool for k in FLAGS) and row["commonFault"] == ("common" in kinds),
                "stratum")
        require(row["freeThrough"] == (row["through"] and row["templateFree"]) and
                row["nonRepeatThrough"] == (row["through"] and row["noPeer"]), "intersection")
        for t in truth:
            if t.startswith("lost:"):
                key = board, t
                label = [row[k] for k in FLAGS if k != "commonFault"]
                require(flags.setdefault(key, label) == label, "changed missing class")
                if group == "main":
                    single[key] += kind == "lost"
                    triple[key] += len(kinds) == 3
        for arm in ARMS:
            v = row[arm]
            for key in ("sites", "edits", "hits", "reasons"):
                strings(v[key], "duplicate "+key)
            require(set(v["hits"]) <= set(truth) & set(v["edits"]) and
                    set(v["edits"]) <= set(v["sites"]), "local attribution")
            require(all(type(v[k]) is bool for k in ("preview", "previewOK", "offered", "written",
                    "correct", "ok", "strict", "covered", "usedPlacement", "rebuilt")), "decision type")
            require(v["preview"] == v["offered"] == bool(v["edits"]) and
                    (v["preview"] or not v["previewOK"]) and v["correct"] ==
                    bool(v["offered"] and truth and v["previewOK"]), "preview")
            require(v["written"] == (v["offered"] and not v["reasons"]) and
                    v["ok"] == (v["written"] and v["correct"]), "acceptance")
            require(v["commonPreview"] == sum(t.startswith("common:") for t in v["hits"]) and
                    v["commonWritten"] == v["commonPreview"] * v["written"], "nominal recovery")
            require(not v["covered"] or row["commonFault"], "coverage")
            require(not v["usedPlacement"] or v["preview"] or "rollback" in v["reasons"] or
                    "failed transaction" in v["reasons"], "unrecorded placement")
            require(v["rebuilt"] == any(t.startswith("lost:") for t in v["hits"]), "geometry")
        require({k: v for k, v in row["B"].items() if k not in ("written","ok","commonWritten","reasons")} ==
                {k: v for k, v in row["C"].items() if k not in ("written","ok","commonWritten","reasons")},
                "candidate mismatch")
        require(set(row["B"]["reasons"]) == set(row["C"]["reasons"]) |
                ({"pin disagreement"} if row["C"]["powerPins"] else set()), "power gate drift")
        for k in ARMS:
            x = row[k]
            require(all(type(x[f]) is int and x[f] >= 0 for f in ("steps","failed","powerPins","variableLibrary"))
                    and x["failed"] <= x["steps"] and not (x["failed"] and x["written"]), "journal")
    require(len(counts) == 12 and all(dict(g) == PLAN for g in counts.values()), "injection schedule")
    require(single == triple and len(+single) == 48, "unpaired missing positions")


def group_stats(rows, arm):
    tally = outcomes(rows, arm)
    entries = [r[arm] for r in rows]
    tally.update(common=sum(r["commonFault"] for r in rows),
                 covered=sum(e["covered"] for e in entries),
                 restored=sum(e["commonPreview"] for e in entries),
                 restoredCovered=sum(e["commonPreview"] for e in entries if e["covered"]),
                 restoredInRelease=sum(e["commonWritten"] for e in entries),
                 missing=sum(any(t.startswith("lost:") for t in r["truth"]) for r in rows),
                 rebuilt=sum(e["rebuilt"] for e in entries),
                 changes=sum(len(e["edits"]) for e in entries),
                 rightChanges=sum(len(e["hits"]) for e in entries),
                 placement=sum(e["usedPlacement"] for e in entries),
                 correctReleaseCommon=sum(e["commonPreview"] for e in entries if e["ok"]),
                 hiddenRecovered=sum(e["simulation"] == "semantic" for e in entries),
                 functionalPreviews=sum(e["functional"] for e in entries),
                 functionalAccepted=sum(e["functional"] and e["written"] for e in entries),
                 powerCases=sum(bool(e["powerPins"]) for e in entries),
                 repeatedReview=sum(e["steps"] >= 3 for e in entries),
                 allTargets=sum(bool(r["truth"]) and set(r[arm]["hits"]) == set(r["truth"]) for r in rows),
                 releasedWithPower=sum(e["written"] and bool(e["powerPins"]) for e in entries),
                 literalChecks=sum(e["literal"] for e in entries),
                 strict=sum(e["strict"] and e["ok"] for e in entries))
    return tally


def summary(rows):
    validate(rows)
    main = [r for r in rows if r["group"] == "main"]
    groups = dict(main=main, residual=[r for r in rows if r["group"] == "residual"],
                  triple=[r for r in main if len(r["truth"]) == 3],
                  commonTriple=[r for r in main if r["kind"] == "lost-common-open"],
                  splitTriple=[r for r in main if r["kind"] == "lost-value-open"],
                  lost=[r for r in main if r["kind"] == "lost"],
                  templateFree=[r for r in main if r["templateFree"]],
                  templateFreeSingle=[r for r in main if r["templateFree"] and r["kind"] == "lost"],
                  templateFreeTriple=[r for r in main if r["templateFree"] and len(r["truth"]) == 3],
                  multipleSheets=[r for r in main if r["sheets"] > 1],
                  noPeer=[r for r in main if r["noPeer"]])
    groups.update({k: [r for r in main if r["board"] == k] for k in sorted({r["board"] for r in main})})
    return {g: {a: group_stats(items, a) for a in ARMS} for g, items in groups.items()}


def verify(path):
    report = json.loads(Path(path).read_bytes())
    stats = summary(report["rows"])
    require(stats == report["summary"], "published count drift")
    for arm, item in stats["main"].items():
        print(arm, item)
    return stats


if __name__ == "__main__":
    verify(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE/"report.json")
