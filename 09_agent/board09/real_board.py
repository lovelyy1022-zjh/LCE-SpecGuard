"""Whole-file EAGLE replay. The scanner sees only the variant, no fault manifest."""
import sys
from pathlib import Path
from collections import Counter
from eagle_board import discover,repair_pair,patch,mapping,need,pack,scan
from eagle_copy import original,write_pair,read_pair,REGISTRY
from score_board import row,aggregate
from trial_board import manifest,canonical,sha,load

# Ground truth used only in the fixture maker and scorer. Values differ from the previous run.
FAULTS = [
    {"R9":("D-","18K","270K"),"R10":("D-","15K","180K"),
     "R11":("D+","22K","270K"),"R12":("D+","12K","180K")},
    {"R5":("shunt","0.025","0.4")},
    {"R1":("SCL","1.5k","15k"),"R2":("SDA","1.5k","15k")},
    {"R1":("N$2","330","3.3k"),"C1":("N$2","0.22uF","4.7uF"),
     "R2":("VDD","22","390"),"C2":("VDD","2.2nF","47nF")}]
DOUBLE = {0:[("R9","R11"),("R10","R12")],2:[("R1","R2")],3:[("R1","C2"),("C1","R2")]}


def examples(index,original_pair):
    table = FAULTS[index]
    yield "clean",{}
    for ref,(_,low,high) in table.items():
        for val in (low,high):
            yield "single",{ref:val}
    for first,second in DOUBLE.get(index,[]):
        yield "double",{first:table[first][1],second:table[second][2]}
    # Coverage audit. These are value deviations, not labelled electrical failures.
    for r in sorted(mapping(original_pair)[1]):
        if r[:1] in ("R","C") and r[1:].isdigit() and r not in table:
            yield "outside",{r:"390k" if r.startswith("R") else "3.3pF"}


def run(sources,output):
    output.mkdir()
    rows,inventory = [],[]
    for i in range(len(REGISTRY)):
        raw = original(sources,i)
        parts = mapping(raw)[0]
        for group,edits in examples(i,raw):
            data = raw
            for r,value in edits.items():
                data = patch(data,r,parts[r].get("value"),value)
            folder = output/f"v{len(rows):02d}"
            folder.mkdir()
            write_pair(folder,data)
            report,coverage = repair_pair(read_pair(folder),folder/"result")
            if not edits:
                inventory.append({k:coverage[k] for k in ("contacts","passives","covered")})
            restored = read_pair(folder/"result")
            need(read_pair(folder)==data,"source drift")
            clean = scan(discover(restored)[0])["action"]=="clean"
            if group=="outside":
                need(set(edits)<=set(coverage["unassessed"]),"coverage classification")
            expected = {FAULTS[i][r][0] for r in edits if r in FAULTS[i]}
            item = row(folder.name,edits,report["failed"],report.get("selected",{}),clean,expected)
            item.update(project=i,group=group,exactBytes=raw==restored,action=report["action"],
                        unassessed=coverage["unassessed"])
            rows.append(item)
        need(original(sources,i)==raw,"original changed")
    (output/"results.json").write_bytes(pack(rows))
    valid = [r for r in rows if r["group"]!="outside"]
    outside = [r for r in rows if r["group"]=="outside"]
    return dict(inventory=inventory,all=aggregate(valid),
        groups={g:aggregate([r for r in valid if r["group"]==g]) for g in ("single","double","clean")},
        exactOriginal=sum(r["faulty"] and r["exactBytes"] for r in valid),
        unassessed=len(outside),outsideEdits=sum(bool(r["selected"]) for r in outside),
        outsideFlags=sum(r["detected"] for r in outside),digest=canonical(manifest(output)))


if __name__=="__main__":
    print(pack(run(Path(sys.argv[1]),Path(sys.argv[2]))).decode())
