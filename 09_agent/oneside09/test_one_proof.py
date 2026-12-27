"""Synthetic safety checks under pytest. Optional offline historical replay when run directly."""
import json
from pathlib import Path
import sys
from xml.etree import ElementTree as ET

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import one_proof as op
from reblind09.test_reblind_equivalence import fixture,raw


def schematic(passives,devices):
    """Generate a minimal connected pair. Names, values and pin roles are separate inputs."""
    doc = fixture(tuple(passives))
    s,b = doc["sch"],doc["brd"]
    ns,bs = s.find(".//nets"),b.find(".//signals")
    ns.clear()
    bs.clear()
    port = {}
    def connect(ref, name, n, pad):
        if n not in port:
            net = ET.SubElement(ET.SubElement(ns,"net",name=n),"segment")
            copper = ET.SubElement(bs,"signal",name=n)
            port[n] = net,copper
        net,copper = port[n]
        ET.SubElement(net,"pinref",part=ref,pin=name,gate="G")
        ET.SubElement(copper,"contactref",element=ref,pad=pad)
    for ref,(value,choice,a,bnet) in passives.items():
        part,element = items(doc,ref)
        part.set("value",value)
        element.set("value",value)
        for default in element.findall("attribute"):
            element.remove(default)
        if choice:
            part.set("technology",choice)
        ds = s.find(".//deviceset[@name='"+ref[0]+"']/devices/device")
        if ds.find("technologies") is None:
            ET.SubElement(ds,"technologies")
        if not any(x.get("name")==choice for x in ds.findall("technologies/technology")):
            ET.SubElement(ds.find("technologies"),"technology",name=choice)
        connect(ref,"1",a,"1")
        connect(ref,"2",bnet,"2")
    for i,(model,mark,pins) in enumerate(devices):
        ref = "U"+str(i+1)
        symbol = ET.SubElement(s.find(".//symbols"),"symbol",name=model)
        ds = ET.SubElement(s.find(".//devicesets"),"deviceset",name=model)
        ET.SubElement(ET.SubElement(ds,"gates"),"gate",name="G",symbol=model)
        dev = ET.SubElement(ET.SubElement(ds,"devices"),"device",name="",package=model)
        con = ET.SubElement(dev,"connects")
        pkg = ET.SubElement(b.find(".//packages"),"package",name=model)
        ET.SubElement(s.find(".//parts"),"part",name=ref,deviceset=model,
                      library="passives",value=mark,device="")
        ET.SubElement(s.find(".//instances"),"instance",part=ref,x="11",y=str(i),gate="G")
        ET.SubElement(b.find(".//elements"),"element",name=ref,x="10",y=str(i),
                      library="passives",value=mark,package=model)
        for j,(pin,n) in enumerate(pins.items()):
            pad = str(j+1)
            ET.SubElement(symbol,"pin",name=pin,x=pad,y="0",direction="pas")
            ET.SubElement(con,"connect",gate="G",pin=pin,pad=pad)
            ET.SubElement(pkg,"smd",name=pad,x=pad,y="0",dx="0.6",dy="0.8",layer="1")
            connect(ref,pin,n,pad)
    return doc


def items(doc,ref="R1"):
    return [doc[side].find(".//"+tag+"[@name='"+ref+"']")
            for side,tag in (("sch","part"),("brd","element"))]


def attach(node,mpn="RC0603FR-0710KL",brand="Yageo Corp."):
    ET.SubElement(node,"attribute",name="Manufacturer Part Number",value=mpn)
    ET.SubElement(node,"attribute",name="Manufacturer",value=brand)


def translator(choice="10K",ref="R1"):
    doc = schematic({ref:("220R",choice,"VIN","CLK"), "R2":("10k","10K","VIN","DATA")},
                    [("TXS0102","",dict(A1="CLK",A2="DATA",B1="K2",B2="D2",
                                        VA="VIN",VB="VOUT",GND="GND"))])
    return doc


@pytest.mark.parametrize("side",[0,1])
def test_masking_and_real_pin_match(side):
    doc = translator()
    attach(items(doc)[side])
    cards = []
    for left,right,conflict in [("220R","220",True),("1M","1M",True),("10k","10000",False),
                                ("10k","1M",False)]:
        for node,value in zip(items(doc),[left,right]):
            node.set("value",value)
        pair = raw(doc)
        before = pair.copy()
        answers = op.infer_all(pair,{},())
        assert pair==before and sorted(answers)==["R1","R2"]
        found = answers["R1"]
        assert found["single"] and found["unique"] and found["q"]==10000
        assert not found["block"] and found["conflict"]==conflict
        assert found["operating"]["effectiveOhm"]==5000
        assert "RC0603FR" not in json.dumps(answers,allow_nan=False)
        assert "CLK" not in json.dumps(answers,allow_nan=False)
        cards.append(found["evidence"])
    assert all(item==cards[0] for item in cards)


@pytest.mark.parametrize("issue",[
    "absent","library","supplier","noRole","noSelector","unrelatedPeer","malformed",
    "unknownBrand","unlinkedCode","copied","missing","trial","unbound","counterpart"])
def test_reject_false_corroboration(issue):
    ref = "R90001" if issue=="missing" else "R1"
    doc = translator("" if issue=="noSelector" else "10K",ref)
    s,b = items(doc,ref)
    if issue not in {"absent","library","supplier","unlinkedCode"}:
        attach(b,brand="other" if issue=="unknownBrand" else "Yageo")
    if issue=="library":
        attach(doc["sch"].find(".//technology"))
    elif issue=="supplier":
        ET.SubElement(b,"attribute",name="DIGIKEY",value="RC0603FR-0710KL")
    elif issue=="unlinkedCode":
        ET.SubElement(b,"attribute",name="MPN",value="RC0603FR-0710KL")
        ET.SubElement(s,"attribute",name="MF",value="Yageo")
    elif issue=="malformed":
        b.find("attribute").set("value","RC0603FR-0710KL/rev")
    elif issue=="counterpart":
        doc["brd"].find(".//signal[@name='DATA']").clear()
    elif issue=="unbound":
        s.set("technology","UNKNOWN")
    elif issue=="noRole":
        doc["sch"].find(".//part[@name='U1']").set("value","different")
    elif issue=="unrelatedPeer":
        for node in items(doc,"R2"):
            node.set("value","2k")
    elif issue=="copied":
        attach(items(doc,"U1")[1])
    trials = [dict(ref=ref,missing=True,votes=[])] if issue=="trial" else []
    hints = {ref:dict(valid=True,estimate=10000,interval=[10000,10000])}
    result = op.infer(raw(doc),ref,hints,trials)
    assert not result["unique"] and result["q"] is None
    assert not result["conflict"] and not result["single"]


@pytest.mark.parametrize("issue",["brand","code","body","selection","libraryCode"])
def test_local_contradiction_never_authorizes(issue):
    doc = translator("4K7" if issue=="selection" else "10K")
    s,b = items(doc)
    attach(b)
    if issue=="brand":
        attach(s,brand="Vishay")
    elif issue=="code":
        attach(s,"RC0603FR-074K7L")
    elif issue=="libraryCode":
        attach(doc["sch"].find(".//technology"),"RC0603FR-074K7L")
    elif issue=="body":
        doc["brd"].find(".//package/smd").set("x","-4")
    results = op.infer_all(raw(doc))
    r = results["R1"]
    assert r["block"] and not r["unique"] and not r["conflict"] and r["q"] is None
    assert not results["R2"]["block"]


@pytest.mark.parametrize("kind,model,expected",[
    ("R","R0603","0603"),("R","0603-RES","0603"),("C","0805-CAP","0805"),
    ("R","R_0603_1608Metric","0603"),("R","0603M","0201"),("C","CAPC1608X90N","0603"),
    ("R","R_0603_2012Metric",None),("R","R0805_0603",None),("R","C0603",None),
    ("R","SOT23-0603",None),("R","R_0603_1608Metric_Pad0.98x0.95mm_HandSolder","0603")])
def test_package_formats(kind,model,expected):
    assert op._case(kind,model)==expected


@pytest.mark.parametrize("kind,brand,mpn,size,q",[
    ("R","Yageo (Phycomp)","RC0603FR-0733K2L","0603",33200),
    ("R","Vishay Draloric","CRCW060310R0FKEAHP","0603",10),
    ("R","Panasonic Electronic Components","ERJ-6GEYJ331V","0805",330),
    ("C","Murata Manufacturing Co., Ltd.","GCM155R71C104KA55D","0402",100000),
    ("C","KEMET","C0603C104K5RACTU","0603",100000),
    ("C","TDK Corp.","CGA5L1X7S1A226M160AC","1206",22000000)])
def test_component_families(kind,brand,mpn,size,q):
    assert op._decode(kind,brand,mpn)[1:]==(size,q)
    assert not op._decode(kind,brand+" unrelated",mpn)
    assert not op._decode(kind,brand,mpn+"/substitute")


def test_converter_needs_exact_inductor_and_output_capacitor():
    doc = schematic({"C1":("1uF","22UF","OUT","GND")},[
        ("TPS63900","",dict(LX1="SW1",LX2="SW2",VOUT="OUT",GND="GND",VIN="IN")),
        ("L","2.2uH",{"1":"SW1","2":"SW2"})])
    attach(items(doc,"C1")[1],"GRM188R61A226ME15D","Murata")
    proof = op.infer(raw(doc),"C1")
    assert proof["q"]==22000000 and proof["single"] and proof["conflict"]
    items(doc,"U2")[0].set("value","470uH")
    assert not op.infer(raw(doc),"C1")["unique"]


def test_copied_part_on_another_rail_does_not_prove_target():
    doc = schematic({"C1":("1nF","100nF","OUT","GND"),"C2":("100nF","100nF","VCC","GND")},[
        ("IC","",dict(VOUT="OUT",GND="GND",VIN="IN"))])
    for ref in ("C1","C2"):
        attach(items(doc,ref)[1],"GRM188R71C104KA01D","Murata")
    assert not op.infer(raw(doc),"C1")["unique"]


def test_feedback_divider_checks_other_leg_before_repair():
    doc = schematic({"R1":("22","33.2K","OUT","FB"),"R2":("10k","10K","FB","GND"),
                     "C1":("22uF","","OUT","GND")},[
        ("TPS562209","",dict(SW="SW",VFB="FB",GND="GND",VIN="IN")),
        ("INDUCTOR","2.2uH",{"1":"SW","2":"OUT"})])
    attach(items(doc)[1],"RC0603FR-0733K2L")
    attach(items(doc,"R2")[1])
    proof = op.infer(raw(doc),"R1")
    assert proof["single"] and proof["operating"]["outputV"]==pytest.approx(3.3048)
    assert proof["operating"]["nominalOutputV"]==3.3
    for n in items(doc,"C1"):
        n.set("value","2uF")
    assert not op.infer(raw(doc),"R1")["unique"]
    for n in items(doc,"C1"):
        n.set("value","22uF")
    items(doc,"R2")[1].set("value","220")
    assert not op.infer(raw(doc),"R1")["unique"]


def test_unsupported_package_is_not_a_global_veto():
    doc = translator()
    attach(items(doc)[1])
    doc["brd"].find(".//package").set("name","SPECIAL")
    for part in ("R1","R2"):
        items(doc,part)[1].set("package","SPECIAL")
    doc["sch"].find(".//deviceset[@name='R']/devices/device").set("package","SPECIAL")
    result = op.infer(raw(doc),"R1")
    assert not result["unique"] and not result["block"] and not result["conflict"]


def test_paired_ordering_code_survives_generic_technology_default():
    doc = translator()
    left,right = items(doc)
    attach(left,brand="Yageo Corporation")
    attach(right,mpn="RC0603FR0710KL",brand="Yageo (Phycomp)")
    ET.SubElement(doc["sch"].find(".//technology"),"attribute",name="MFR",value="other")
    result = op.infer(raw(doc),"R1")
    assert result["unique"] and not result["single"] and result["conflict"]


def test_repeated_part_identity_needs_a_matching_other_instance():
    doc = translator()
    attach(items(doc)[1])
    attach(items(doc,"R2")[1])
    first = op.infer_all(raw(doc))
    assert first["R1"]["conflict"] and first["R1"]["q"]==10000
    assert not first["R2"]["unique"]
    for node in items(doc,"R2"):
        node.set("value","22")
    changed = op.infer_all(raw(doc))
    assert all(not r["unique"] and not r["conflict"] for r in changed.values())


def test_resolve_controller_by_pins_and_manufacturer_code():
    doc = schematic({"C1":("10nF","100nF","BST","SW")},[
        ("TPS56*209","",dict(SW="SW",VBST="BST",GND="GND",VIN="IN"))])
    attach(items(doc,"C1")[1],"GCM188R71E104KA57D","Murata")
    assert not op.infer(raw(doc),"C1")["unique"]
    attach(items(doc,"U1")[1],"TPS562209DDCT","TI")
    check = op.infer(raw(doc),"C1")
    assert check["single"] and check["conflict"] and check["q"]==100000
    attach(items(doc,"U1")[0],"unrelated","TI")
    assert not op.infer(raw(doc),"C1")["unique"]


def test_supervisor_reference_needs_a_matching_load():
    monitor = ("MIC842","",dict(INP="SENSE",VDD="SYS",GND="GND",OUT="ALARM"))
    load = ("TPS22917","",dict(VIN="BATTERY",GND="GND",VOUT="POWER"))
    parts = {"R1":("10k","220K","BATTERY","SENSE"),"R2":("750k","750K","SENSE","GND")}
    for devices in ([monitor],[monitor,load]):
        doc = schematic(parts,devices)
        attach(items(doc)[1],"RC0603FR-07220KL")
        attach(items(doc,"R2")[1],"RC0603FR-07750KL")
        proof = op.infer(raw(doc),"R1")
        if load in devices:
            assert proof["single"] and proof["operating"]["tripV"]==pytest.approx(1.603733)
        else:
            assert not proof["unique"]


def test_same_voltage_bank_needs_live_peer_and_supply_pin():
    doc = schematic({"C1":("1nF","100nF","OUT","GND"),"C2":("100nF","","OUT","GND")},[
        ("IC","",dict(VOUT="OUT",VIN="IN",GND="GND"))])
    attach(items(doc,"C1")[1],"GRM188R71C104KA01D","Murata")
    before = op.infer(raw(doc),"C1")
    assert before["conflict"] and before["operating"]["totalPF"]==200000
    items(doc,"C2")[0].set("value","220nF")
    assert not op.infer(raw(doc),"C1")["unique"]


def test_new_batch_uses_one_parse_and_masks_every_target(monkeypatch):
    doc = translator()
    attach(items(doc)[1])
    data = raw(doc)
    calls = []
    show = op.base._proof
    def observe(ctx, ref, wide, trials):
        calls.append(ref)
        return show(ctx, ref, wide, trials)
    monkeypatch.setattr(op.base,"_proof",observe)
    op.base._parse.cache_clear()
    proofs = op.infer_all(data)
    assert calls==list(proofs)==["R1","R2"]
    assert op.base._parse.cache_info().misses==1
    assert all(not (v["block"] and v["unique"]) and
               (v["unique"] or v["q"] is None) for v in proofs.values())
    assert proofs==op.infer_all(data)
    assert op.base._parse.cache_info().hits==1


def replay():
    """Read only the historical public development cohort. Write no repair files."""
    from collections import Counter
    from fractions import Fraction
    from single_inputs import b, obj, read, sha, check
    from joint_scan import gate, marked

    root = Path(__file__).resolve().parents[2]/"artifacts"/"branchwise09"/"run1"
    source = root/"truth"/"manifest.json"
    check(sha(source.read_bytes())==obj(root/"freeze.json")["seal"],"old labels changed")
    metadata = obj(source)
    ledger = obj(root/"branch-report.json")
    check(sha((root/"locked.json").read_bytes())==ledger["seal"],"old decisions changed")
    stats = Counter()
    unique = set()
    singles = set()
    originals = {}
    for row in ledger["rows"]:
        if row["group"]!="main":
            continue
        key = row["id"]
        case = metadata["cases"][key]
        pair = b._seal_read(root/"inbox"/key,case["files"])
        prior = obj(root/"revised"/key/"staged.json")["new"]
        opts = prior["wide"],prior["trials"]
        proofs = op.infer_all(pair,*opts)
        json.dumps(proofs,allow_nan=False)
        _,parts,doc = op.base._parse(**pair)[:3]
        check(set(proofs)==set(parts),"missed target")
        sites = {s[7:] for s in case["sites"] if s.startswith("common:")}
        alarms = {r for r,v in proofs.items() if v["conflict"]}
        stats["main"] += 1
        stats["screened"] += len(proofs)
        stats["extra"] += len(alarms-sites)
        stats["conflict"] += len(alarms)
        stats["blocked"] += sum(v["block"] for v in proofs.values())
        if not case["sites"]:
            stats["controls"] += 1
            stats["controlTargets"] += len(proofs)
            stats["controlIdentified"] += sum(v["unique"] for v in proofs.values())
            stats["controlConflict"] += len(alarms)
            stats["controlBlocked"] += sum(v["block"] for v in proofs.values())
        if row["C"]["written"]:
            preview = read(root/"loops"/key/"examined")
            queried = op.infer_all(preview,*opts)
            category = "acceptedCorrect" if row["C"]["ok"] else "acceptedError"
            stats[category] += 1
            stats[category+"Detected"] += any(v["conflict"] for v in queried.values())
        for ref in sites:
            stats["common"] += 1
            proof = proofs.get(ref,{})
            if not proof.get("unique"):
                continue
            stats["identified"] += 1
            stats["single"] += proof["single"]
            unique.add((case["origin"],ref))
            if proof["single"]:
                singles.add((case["origin"],ref))
            if case["origin"] not in originals:
                origin = case["origin"]
                gold = b._seal_read(root/"truth"/"originals"/origin,metadata["originals"][origin])
                originals[origin] = op.base._parse(**gold)[1]
            gold = originals[case["origin"]][ref]
            stats["correct"] += all((v:=op.rated(gold[k],gold["kind"])) and float(v[0])==proof["q"]
                                    for k in ("sch","pcb"))
            if not proof["conflict"]:
                continue
            q = marked(Fraction(str(proof["q"])),ref[0])
            edited = gate.assemble(doc,{"common:"+ref:q},None)
            final = op.infer_all(edited,*opts)[ref]
            stats["stable"] += (final["unique"] and final["q"]==proof["q"] and
                                final["comparable"] and not final["conflict"])
    check(stats["main"]==240 and stats["controls"]==36 and stats["common"]==72,"incomplete replay")
    return dict(stats,distinct=len(unique),projects=len({o for o,r in unique}),
                singleDistinct=len(singles),singleProjects=len({o for o,r in singles}))


if __name__=="__main__":
    print(json.dumps(replay(),sort_keys=True))
