"""Extract regression operating points by package pins and nets, never by fault sites."""
from collections import defaultdict
from pathlib import Path
import argparse
import tempfile
import re
from root_engine import inspect_board,item,verify,need,pack
from eagle_copy import mapping,patch,read_pair,write_pair


def amount(s):
    m=re.fullmatch(r"(\d+(?:\.\d+)?)([kKMnuµp]?)(?:F|ohm)?(?: 1%|/6V|/1% [(]PT2512FK-070R1L[)])?",s)
    need(m is not None,"unsupported value")
    return float(m[1])*{"":1,"k":1000,"K":1000,"M":1e6,"u":1e-6,"µ":1e-6,"n":1e-9,"p":1e-12}[m[2]]


# Illustrative stock by package, independent of measured board and instance values.
CAT={
 "0805-NO":"470 1K 2.2K 10K 33K 49.9K 75K 150K 200K 340K 680K 1.87Mohm 3.3Mohm",
 "2512":"0.05 0.1/1%_ 0.2",
 "RESPACK_4X0603":"2.2K 4.7K 10K 22K",
 "0603-NO":"1K 4.7K 10K 22K",
 "0603-RES":"1k 2.2k 4.7k 10k 22k",
 "0402-TIGHT":"47 100 220 470 1k 2.2k 4.7k 10k"}
CAP={"EIA3528-21/B-R":"22uF 47uF 100uF/6V 220uF",
     "0805-NO":"0.1uF 1uF 2.2uF 4.7uF 10uF 22uF",
     "0603-NO":"10nF 0.1µF 1uF",
     "0603-CAP":"10nF 0.1uF 1uF",
     "0402-TIGHT":"1nF 10nF 100nF 1.0uF 10uF"}


def discover(raw):
    sch,el,pads=mapping(raw)
    wires=defaultdict(dict)
    for (r,pad),n in pads.items():
        wires[r][pad]=n
    parts,blocks,stock,text={},{},{},{}
    for r in sorted(wires):
        if not re.fullmatch("[RC][0-9]+",r):
            continue
        p=el[r]
        package=p.get("package")
        label=p.get("value")
        need(sch[r].get("value")==label,"SCH/PCB disagreement")
        kind=r[0]
        tol=.01 if kind=="R" else .1
        parts[r]=dict(kind=kind,value=amount(label),nodes=sorted(wires[r].values()),package=package,tol=tol)
        for v in (CAT if kind=="R" else CAP).get(package,"").split():
            if package=="0805-NO" and v in ("49.9K","75K"):
                v+=" 1%"
            if v=="0.1/1%_":
                v="0.1/1% (PT2512FK-070R1L)"
            sku=package+"/"+v
            text[sku]=v
            stock[sku]=item(kind,amount(v),package,1,20,tol)
    def one(k,x,y):
        r,=[r for r,p in parts.items() if r[0]==k and p["nodes"]==sorted([x,y])]
        return r
    def chip(name):
        r,=[r for r in wires if el[r].get("value")==name]
        return wires[r]
    def put(key,refs,mode,drive,*bounds):
        blocks[key]=dict(refs=refs,mode=mode,drive=drive,limits=list(bounds))
    def sink(key,r,volts,lo,hi):
        put(key,[r],"sink",volts,(lo,hi))
    def bypass(net,charge,lo,hi):
        bank=[r for r,p in parts.items() if r[0]=="C" and p["nodes"]==sorted([net,"GND"])]
        put(net,bank,"bank",charge,(lo,hi))
    def pull(net,low,high):
        r,=[r for r,p in parts.items() if r[0]=="R" and net in p["nodes"]]
        end,=[n for n in parts[r]["nodes"] if n!=net]
        need(any(w.get("2")=="VCC" and end in (w.get("1"),w.get("3")) and
                 "JUMPER" in el[j].get("package","") for j,w in wires.items()),"missing jumper")
        sink(net,r,3.3,low,high)

    ids={p.get("value") for p in el.values()}
    if "TPS61090RSAR" in ids:
        ic=chip("TPS61090RSAR")
        for key in ("D+","D-"):
            put(key,[one("R","5.0V",key),one("R",key,"GND")],"divider",5,(1.9,2.1),(36e-6,44e-6))
        put("sense",[one("R","VBAT",ic["9"]),one("R",ic["9"],"GND")],
            "divider",3.3,(.45,.57),(1.25e-6,1.8e-6))
        put("regulation",[one("R","5.0V",ic["14"]),one("R",ic["14"],"GND")],
            "feedback",.5,(4.8,5.55),(2.1e-6,2.9e-6))
        sink("enable",one("R","VBAT",ic["11"]),3.3,7e-6,14e-6)
        led=chip("GREEN")
        sink("indicator",one("R",next(n for n in led.values() if n!="5.0V"),"GND"),3,.002,.004)
        red=chip("RED")
        sink("warning",one("R",next(n for n in red.values() if n!="GND"),chip("MMUN2133LT1G")["C"]),1.3,.0009,.0017)
        bypass("VBAT",1e-6,.07,.15)
        bypass("5.0V",1e-5,.07,.15)
    elif "INA219BIDCNT" in ids:
        ic=chip("INA219BIDCNT")
        put("shunt",[one("R",ic["1"],ic["2"])],"shunt",1,(.09,.11))
        array,=[r for r,p in parts.items() if p["package"]=="RESPACK_4X0603"]
        w=wires[array]
        need([(w[str(i)],w[str(9-i)]) for i in range(1,5)]==
             [("SCL","VCC"),("SDA","VCC"),("GND","ADDR1"),("GND","ADDR0")],"array wiring")
        sink("array element",array,3.3,.00024,.00043)
        sink("indicator",one("R","VCC",next(n for n in chip("GREEN").values() if n!="GND")),1.3,.00009,.00018)
        bypass("VCC",1e-6,.07,.15)
    elif "MCP4725" in ids:
        ic=chip("MCP4725")
        for pad in ("4","5"):
            pull(ic[pad],.00053,.0009)
        bypass("VCC",1e-8,.07,.15)
        # Address strap state is not specified. Keep its pull resistor unassessed.
    elif "MAX1704X" in ids:
        ic=chip("MAX1704X")
        for pad in ("7","8"):
            pull(ic[pad],.0011,.0019)
        for pad,rail in [("5","VCC"),("6","GND")]:
            sink(ic[pad],one("R",ic[pad],rail),3.3,.0011,.0019)
        for pad,frequency,current in [("2",159,.001),("3",159155,.01)]:
            n=ic[pad]
            put(n,[one("R","V_BATT",n),one("C",n,"GND")],"filter",1,
                (.8*frequency,1.2*frequency),(.8*current,1.2*current))
    else:
        raise ValueError("no validated test profile")
    return dict(parts=parts,stock=stock,blocks=blocks),text,dict(contacts=len(pads),connected=len(wires),
            elements=len(el),passives=len(parts))


def repair(raw,dest):
    before,labels,counts=discover(raw)
    report=inspect_board(before)
    current=mapping(raw)[0]
    data=raw
    undo=[]
    for r,sku in report["selected"].items():
        old,new=current[r].get("value"),labels[sku]
        data=patch(data,r,old,new)
        undo.append((r,new,old))
    need(not dest.exists(),"output exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as t:
        stage=Path(t)/"pair"
        stage.mkdir()
        write_pair(stage,data)
        saved=read_pair(stage)
        after,_,post=discover(saved)
        need(post==counts and mapping(saved)[2]==mapping(raw)[2],"pin drift")
        for r,sku in report["selected"].items():
            after["parts"][r]["sku"]=sku
        verify(before,after,report)
        for args in reversed(undo):
            saved=patch(saved,*args)
        need(saved==raw,"collateral bytes")
        stage.rename(dest)
    return report


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("pair",type=Path)
    p.add_argument("--repair-copy",type=Path)
    args=p.parse_args()
    raw=read_pair(args.pair)
    result=repair(raw,args.repair_copy) if args.repair_copy else inspect_board(discover(raw)[0])
    print(pack(result).decode())
