"""Independent board regression. Limits describe test fixtures, not guaranteed product ratings."""
from collections import Counter
from pathlib import Path
import sys
import tempfile
from analog_net import HERE, need, pack, parse
from eagle_copy import (REGISTRY, patch, original, project, read_pair, write_pair,
                        repair, mapping, quantity)


def ac(node,rail,hz):
    return dict(mode="gain",node=node,input=rail,hz=hz,min=0.64,max=0.78)


def bypass():
    return dict(refs=["C1"],rails={"EXC":1},fixture={"Port":dict(kind="R",value=10,tol=0,
        nodes=["EXC","VCC"])},check=ac("VCC","EXC",159155),
        stock={"C1":["10nF","0.1uF","1uF"]})


def specs():
    sets = [[],[],[],[]]
    for r,s,node in [("R9","R10","D-"),("R11","R12","D+")]:
        sets[0].append(dict(refs=[r,s],rails={"5.0V":5},check=dict(mode="volts",node=node,min=1.9,max=2.1),
            stock={r:["33K 1%","75K 1%","150K 1%"],s:["22K 1%","49.9K 1%","100K 1%"]}))
    shunt = dict(refs=["R5"],rails={"VIN+":5},loads={"VIN-":1},
                 check=dict(mode="watts",resistor="R5",min=0.09,max=0.11),
                 stock={"R5":["0.05","0.1/1% (PT2512FK-070R1L)","0.2"]})
    cap = bypass()
    cap["stock"]["C1"][1] = "0.1µF"
    sets[1].extend([shunt,cap])
    sets[2].append(bypass())
    for ref,bus,rail in [("R1","SCL","N$2"),("R2","SDA","N$1")]:
        sets[2].append(dict(refs=[ref],rails={rail:3.3},loads={bus:0.0002},
            check=dict(mode="volts",node=bus,min=2.15,max=2.55),stock={ref:["2.2k","4.7k","10k"]}))
    sets[3].extend([
        dict(refs=["R1","C1"],rails={"V_BATT":1},check=ac("N$2","V_BATT",159.155),
             stock={"R1":["470","1k","2.2k"],"C1":["0.1uF","1.0uF","10uF"]}),
        dict(refs=["R2","C2"],rails={"V_BATT":1},check=ac("VDD","V_BATT",159155),
             stock={"R2":["47","100","220"],"C2":["1nF","10nF","100nF"]})])
    return sets


def run(root,output):
    output.mkdir()
    results = []
    for index,items in enumerate(specs()):
        raw = original(root,index)
        for spec in items:
            for ref,stock in spec["stock"].items():
                _,original_text,count = project(raw,spec,ref)
                need(original_text in stock and len(stock)==len(set(map(quantity,stock)))==3,"stock scope")
                for selected in stock:
                    faulty = original_text!=selected
                    variant = patch(raw,ref,original_text,selected) if faulty else raw
                    folder = output/f"v{len(results):02d}"
                    folder.mkdir()
                    write_pair(folder,variant)
                    receipt = repair(read_pair(folder),spec,ref,folder/"result")
                    saved = read_pair(folder/"result")
                    restored = saved==raw
                    need(read_pair(folder)==variant,"mutated input")
                    need(mapping(saved)[2]==mapping(raw)[2],"changed PCB network")
                    results.append(dict(board=index,ref=ref,fault=faulty,restored=restored,
                        success=faulty and receipt["action"]=="repaired" and restored,**receipt))
        need(original(root,index)==raw,"source changed")
    summary = []
    for index in range(len(REGISTRY)):
        rows = [x for x in results if x["board"]==index]
        summary.append(dict(contacts=rows[0]["contacts"],variants=len(rows),
            checks=len({x["ref"] for x in rows}),defects=sum(x["fault"] for x in rows),
            detected=sum(x["fault"] and x["initial"]=="fault" for x in rows),
            repaired=sum(x["success"] for x in rows),
            cleanFalse=sum(not x["fault"] and x["initial"]!="pass" for x in rows),
            cleanEdits=sum(not x["fault"] and not x["restored"] for x in rows)))
    (output/"details.json").write_bytes(pack(results))
    return summary


if __name__=="__main__":
    store = Path(sys.argv[1])
    if "--replay" in sys.argv:
        with tempfile.TemporaryDirectory(dir=store) as tmp:
            dest = Path(tmp)/"replay"
            result = run(store/"sources",dest)
            need((store/"eagle"/"details.json").read_bytes()==(dest/"details.json").read_bytes(),"replay")
    else:
        result = run(store/"sources",store/"eagle")
    print(result)
