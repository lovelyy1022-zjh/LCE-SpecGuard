"""Discover electrically specified branches from the complete schematic/pad map."""
from collections import defaultdict
from pathlib import Path
import tempfile
from board_scan import scan,need,pack,verify
from eagle_copy import mapping,quantity,patch,write_pair,read_pair
from fixtures_board import item

# Requirements use interfaces and test conditions, never board designators or a fault location.
def discover(raw):
    sch,elements,pads = mapping(raw)
    nets = defaultdict(list)
    for (ref,pad),net in pads.items():
        nets[ref].append(net)
    parts,rails,loads,checks,stock,text = {},{"GND":0},{},{},{},{}
    active = {x for x in nets if x[:1] in ("R","C") and x[1:].isdigit()}

    def add(ref,options):
        p = elements[ref]
        value,pkg = p.get("value"),p.get("package")
        need(sch[ref].get("value")==value and ref not in parts,"part mismatch")
        tol = .01 if ref.startswith("R") else .10
        parts[ref] = dict(nodes=sorted(nets[ref]),value=quantity(value),kind=ref[0],package=pkg,tol=tol)
        for label in options:
            sku = pkg+"/"+label
            stock[sku] = item(ref[0],quantity(label),pkg,1,25,tol)
            text[sku] = label

    def find(prefix,x,y):
        return [r for r in sorted(active) if r.startswith(prefix) and sorted(nets[r])==sorted([x,y])]
    def only(prefix,x,y):
        ref, = find(prefix,x,y)
        return ref

    present = set(pads.values())
    for node in ("D+","D-"):
        if node in present and "5.0V" in present:
            rails["5.0V"]=5
            for rail in ("5.0V","GND"):
                add(only("R",node,rail),["33K 1%","49.9K 1%","75K 1%","150K 1%"])
            checks[node]=dict(mode="volts",node=node,min=1.9,max=2.1)
    if {"VIN+","VIN-"}<=present:
        r = only("R","VIN+","VIN-")
        add(r,["0.05","0.1/1% (PT2512FK-070R1L)","0.2"])
        rails["VIN+"]=5
        loads["VIN-"]=1
        checks["shunt"]=dict(mode="watts",resistor=r,min=.09,max=.11)
    if "VOUT" in present and {"VCC","SCL","SDA"}<=present:
        for line in ("SDA","SCL"):
            r, = [r for r in active if r.startswith("R") and len(nets[r])==2 and line in nets[r]]
            other, = [n for n in nets[r] if n!=line]
            rails[other]=3.3
            loads[line]=.0002
            add(r,["2.2k","4.7k","10k"])
            checks[line]=dict(mode="volts",node=line,min=2.15,max=2.55)
    if "V_BATT" in present:
        rails["V_BATT"]=1
        for r in sorted(active):
            if not r.startswith("R") or len(nets[r])!=2 or "V_BATT" not in nets[r]:
                continue
            node, = [n for n in nets[r] if n!="V_BATT"]
            if not find("C",node,"GND"):
                continue
            add(r,["47","100","220","470","1k","2.2k"])
            add(only("C",node,"GND"),["1nF","10nF","100nF","1.0uF","10uF"])
            checks[node]=dict(mode="gain",node=node,input="V_BATT",min=.64,max=.78,
                              hz=159155 if node=="VDD" else 159.155)
    need(checks,"no recognized measurement interface")
    return (dict(parts=parts,rails=rails,loads=loads,checks=checks,stock=stock),
            dict(contacts=len(pads),passives=len(active),covered=len(parts),
                 unassessed=sorted(active-parts.keys())),text)


def repair_pair(raw,dest):
    """No source templates or correct files are supplied to this operation."""
    before,coverage,labels = discover(raw)
    report = scan(before)
    edits = report.get("selected",{})
    current = mapping(raw)[0]
    candidate = raw
    inverse = []
    for ref,sku in edits.items():
        old,new = current[ref].get("value"),labels[sku]
        candidate = patch(candidate,ref,old,new)
        inverse.append((ref,new,old))
    need(not dest.exists(),"existing output")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp)/"board"
        stage.mkdir()
        write_pair(stage,candidate)
        saved = read_pair(stage)
        after,post,_ = discover(saved)
        need(post==coverage and mapping(saved)[2]==mapping(raw)[2],"layout drift")
        if edits:
            # SKU is a planning field, not an EAGLE XML property.
            for ref,sku in edits.items():
                after["parts"][ref]["sku"] = sku
            verify(before,after,edits)
        for args in reversed(inverse):
            saved = patch(saved,*args)
        need(saved==raw,"unselected byte change")
        stage.rename(dest)
    return report,coverage


if __name__=="__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("input",type=Path)
    p.add_argument("--repair-copy",type=Path)
    a = p.parse_args()
    raw = read_pair(a.input)
    if a.repair_copy:
        report,coverage = repair_pair(raw,a.repair_copy)
    else:
        board,coverage,_ = discover(raw)
        report = scan(board)
    print(pack(dict(review=report,coverage=coverage,fullCoverage=not coverage["unassessed"],
                    scope="recognized branches only",releaseReady=False)).decode())
