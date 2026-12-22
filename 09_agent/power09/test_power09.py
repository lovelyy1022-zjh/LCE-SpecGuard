import pytest
import json
from power import HERE,MODELS,digest,read,models,electrical_data,parse_pair
from versions import checked,bom
from engine import dangling,capacitor_intent
from native_power import plan_four
from review_power import evidence


def release(data,rev="r1"):
    return dict(project="demo",revision=rev,sha256=digest(data))


def test_binding(tmp_path):
    data=b"Quantity,Designator,Footprint,Value\n2,\"C1,C2\",0603,100nF\n"
    src=tmp_path/"b.csv"
    src.write_bytes(data)
    known=bom(src,release(data),"demo","r1")
    assert list(known)==["C1","C2"] and known["C1"]["value"]=="100nF"
    for project,rev in [("demo","r2"),("other","r1")]:
        with pytest.raises(ValueError):
            checked(src,release(data),project,rev)
    src.write_bytes(data+b" ")
    with pytest.raises(ValueError,match="file changed"):
        bom(src,release(data),"demo","r1")


@pytest.mark.parametrize("refs",["C1,C1","C1","C1,","A/1,A2"])
def test_quantity_or_identity(tmp_path,refs):
    src=tmp_path/"b.csv"
    data=f'Quantity,Designator,Footprint,Value\n2,"{refs}",0603,1uF\n'.encode()
    src.write_bytes(data)
    with pytest.raises(ValueError):
        bom(src,release(data),"demo","r1")


def test_wrong_history(tmp_path):
    src=tmp_path/"b.csv"
    src.write_text("Quantity,Designator,Footprint,Value\n1,R1,0603,1K\n")
    b=release(src.read_bytes())
    m=dict(bom=b,history=dict(revision="r1",sch=b,brd=b))
    with pytest.raises(ValueError,match="prior pair"):
        evidence("demo","r1",m,src,src,src)
    m["history"]["revision"]="r0"
    with pytest.raises(ValueError,match="wrong release"):
        evidence("demo","r1",m,src,src,src)


def test_native_bom():
    from native_power import BOM,REV
    items=bom(HERE.parents[1]/"输出"/"BOM.xlsx",BOM,"555",REV)
    assert len(items)==31 and items["R8"]["sku"]=="C22961"


def test_native_layers():
    r=read(HERE/"native.json")
    assert set(r["layers"])==set(r["copper"])=={1,2,15,16}
    assert r["rollback"] and r["originalUnchanged"] and r["unselectedUnchanged"]
    assert r["missingDRC"]==0 and r["drc"]==[0,1,0,2,0,0] and not r["releaseReady"]
    with pytest.raises(ValueError,match="single open"):
        plan_four({},dict(detailed=dict(violations=[])))


def test_urn_does_not_modify_design():
    data=b'<eagle><schematic><libraries><library name="L" urn="urn:1"/><library name="L"/></libraries></schematic></eagle>'
    doc=parse_pair({"sch":data})
    assert [x.get("name") for x in electrical_data(doc)["sch"].iter("library")]==["urn:1","L"]
    assert [x.get("name") for x in doc["sch"].iter("library")]==["L","L"]


def test_pdn_constraint():
    m={"VCC":{"values":{"C1":1e-9},"mV":90}}
    info={"C1":dict(kind="C",device="CAP",pkg="0603")}
    assert capacitor_intent(info,m)["C1"][0]=="0.1uF"
    info["C1"]["device"]="1NF"
    assert not capacitor_intent(info,m)


def test_orphan_not_a_designator():
    sch=b'<eagle><parts><part name="X" deviceset="GND"/></parts><nets><net name="GND"><segment><pinref part="X"/><wire/></segment></net></nets></eagle>'
    assert dangling(parse_pair({"sch":sch}))==["GND"]
    assert not dangling(parse_pair({"sch":sch.replace(b"<wire/>",b"<wire/><label/>")}))


def test_no_untrusted_models(tmp_path):
    (tmp_path/"bss138").write_text(".include bad")
    with pytest.raises(ValueError):
        models(tmp_path)


def test_frozen():
    seal=read(HERE/"freeze.json")
    result=read(HERE/"results.json")
    assert seal==result["seal"] and seal["models"]==MODELS
    assert all(digest((HERE/path).read_bytes().replace(b"\r\n",b"\n"))==sha for path,sha in seal["code"].items())
    prior={x["repo"].lower() for stage in ("analog09","spice09","intent09")
           for x in read(HERE.parent/stage/"boards.json")}
    boards=read(HERE/"boards.json")
    assert len(boards)==6 and all(b["repo"].lower() not in prior and b["commit"]!=b["history"]["commit"] for b in boards)
    for arm in ("blind","versioned"):
        rows=result[arm]
        assert sum(x["n"] for x in rows["group"].values())==rows["all"]["n"]==seal["cases"]
        assert rows["group"]["control"]["n"]==6
        assert sum(x["fixed"] for x in rows["board"].values())==rows["all"]["fixed"]
    assert result["arrays"]["n"]==48


def test_assumption_never_written(monkeypatch,tmp_path):
    import guard_power
    monkeypatch.setattr(guard_power,"inspect",lambda *args:(
        dict(written=False,why={"C":"fast pulse"},findings={"common:C":None}),{"sch":b"", "brd":b""}))
    dst=tmp_path/"out"
    assert guard_power.review({},(),dest=dst)["reviewOnly"] and not dst.exists()


def test_consensus_is_local():
    from guard_power import inherited_style
    from xml.etree.ElementTree import fromstring
    parts="".join(f'<part name="C{i}" deviceset="CAP" library="lib"/>' for i in range(3))
    instances="".join(f'<instance part="C{i}" x="{i}" y="0" smashed="yes">'
                     f'<attribute name="NAME" x="{i+1}" y="1"/><attribute name="VALUE" x="{i+1}" y="-1"/></instance>'
                     for i in (1,2))
    target='<instance part="C0" x="5" y="0"/>'
    sch=f'<eagle><parts>{parts}</parts><instances>{instances}{target}</instances></eagle>'.encode()
    pair=dict(sch=sch,brd=b"<eagle/>")
    updated=inherited_style(pair,"C0")
    assert fromstring(updated["sch"]).find(".//instance[@part='C0']/attribute").get("x")=="6"
    drift=dict(pair,sch=sch.replace(b'NAME" x="3"',b'NAME" x="4"'))
    assert inherited_style(drift,"C0")==drift


def test_only_coverage_import_changed():
    before=read(HERE/"initial.json")
    after=read(HERE/"freeze.json")
    original=(HERE/"bench_power.py").read_bytes().replace(b"\r\n",b"\n").replace(
        b"from collections import Counter\n",b"",1)
    after["code"]["bench_power.py"]=digest(original)
    assert before==after
