"""Summarize paired outcomes after prediction seal. Do not import from a predictor."""
from collections import Counter
from pathlib import Path
import json
import sys


def read(path):
    return json.loads(path.read_bytes())


def measure(rows):
    controls = [r for r in rows if not r["sites"]]
    bad = [r for r in rows if r["sites"]]
    return dict(n=len(rows), controls=len(controls), defects=len(bad),
                correct=sum(r["correct"] for r in rows),
                falseAlarms=sum(bool(r["found"]) for r in controls),
                detected=sum(bool(r["found"]) for r in bad),
                strict=sum(r["fixed"] for r in bad),
                equivalent=sum(r["equivalent"] for r in bad))


def compare(labels, rows):
    indexed = {a:{r["key"]:r for r in items} for a,items in rows.items()}
    for a,items in indexed.items():
        if items.keys()!=labels.keys() or len(items)!=len(rows[a]):
            raise ValueError("unpaired samples")
        for key,r in items.items():
            if any(labels[key][f]!=r[f] for f in ("board","kind","sites")) or r["failed"]:
                raise ValueError("trial failed or labels changed")
    before,after = indexed["old"],indexed["new"]
    def delta(field):
        return dict(gained=sum(not before[k][field] and bool(r[field]) for k,r in after.items()),
                    lost=sum(bool(before[k][field]) and not r[field] for k,r in after.items()))
    def slices(items):
        unique=[r for r in items if r["unique"]]
        notes=[r for r in items if r["notes"] and not r["found"]]
        rejected=[r for r in items if r["written"] and not r["equivalent"]]
        return dict(overall=measure(items), notesOnly=measure(notes),
                    rejectedCopies=dict(Counter(r["kind"] for r in rejected)),
                    missedOnRejected=dict(Counter(s.split(":")[0] for r in rejected
                                                  for s in set(r["sites"])-set(r["found"]))),
                    uniqueByLibrary={name:measure([r for r in unique
                        if labels[r["key"]]["fixedLibrary"]==value])
                        for name,value in (("generic",False),("fixed",True))},
                    controlsWithAlerts=sorted({r["board"] for r in items if
                                               r["kind"]=="clean" and r["found"]}),
                    coverage={k:sum(r["coverage"][k] for r in items if r["kind"]=="clean")
                              for k in ("used","all")})
    return dict(changes={f:delta(f) for f in ("correct","fixed","equivalent")},
                old=slices(list(before.values())), new=slices(list(after.values())))


if __name__=="__main__":
    root=Path(sys.argv[1])
    print(json.dumps(compare(read(root/"labels.json"),read(root/"scored.json")),indent=2,sort_keys=True))
