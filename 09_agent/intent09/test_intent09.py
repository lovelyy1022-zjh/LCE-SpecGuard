import pytest
from cosim import HERE,read,digest,models,board_deck
from intent import stock,infer,persist
import native_intent as native


def test_sealed():
    seal=read(HERE/"freeze.json")
    for f,sha in seal["code"].items():
        assert digest((HERE/f).read_bytes().replace(b"\r\n",b"\n"))==sha
    result=read(HERE/"results.json")
    assert result["freeze"]==seal
    assert result["synthetic"]["n"]==48
    old={b["repo"].lower() for stage in ("analog09","spice09")
         for b in read(HERE.parent/stage/"boards.json")}
    current={b["repo"].lower() for b in read(HERE/"boards.json")}
    assert not current&old and len(current)==6
    for mode in ("blind","assisted"):
        groups=result[mode]["group"]
        assert sum(g["n"] for g in groups.values())==result[mode]["all"]["n"]==seal["cases"]
        assert groups["control"]["n"]==6 and not groups["control"]["edited"]
        assert sum(g["repaired"] for g in groups.values())==result[mode]["all"]["repaired"]


def test_model_integrity(tmp_path):
    (tmp_path/"semi").write_text(".include bad")
    with pytest.raises(ValueError):
        models(tmp_path)


def resistor(v,name="R",net="SDA"):
    return dict(kind="R",pkg="0603",device=name,value=v,nodes=["VCC",net],groups=[{"1":"VCC","2":net}])


def test_no_text_injection():
    info={"r":resistor("10k",net="SDA\n.include invalid")}
    lines,points,meta=board_deck(info,())
    assert ".include" not in str(lines+points)
    assert meta["used"]=={"r":"R"}
    with pytest.raises(ValueError):
        board_deck({"r":resistor("10k\n.end")},())


def test_evidence():
    info={"a":resistor("1k"),"b":resistor("1k",net="SCL"),"c":resistor("2k",net="INT")}
    sim=dict(weak=[])
    assert infer(info,sim)[0]=={"common:c":("both","c","1k")}
    del info["a"]
    assert not infer(info,sim)[0]
    info["b"]["device"]="2.2KOHM"
    assert infer(info,sim)[0]["common:b"]==("both","b","2.2k")
    assert infer(info,sim,stock(info))[0]["common:b"] is None


def test_ambiguous_inventory():
    info={"a":resistor("1k"),"b":resistor("2k")}
    inventory=stock(info)
    assert all(len(row)==4 for row in inventory)
    info["a"]["value"]="3k"
    assert infer(info,dict(weak=[]),inventory)[0]["common:a"]==("both","a","1k")
    info["b"]["value"]="4k"
    assert infer(info,dict(weak=[]),inventory)[0]=={"common:a":None,"common:b":None}
    info["b"]["value"]="1k"
    info["a"]["value"]="1k"
    assert infer(info,dict(weak=[]),inventory)[0]=={"stock:R/0603":None}


def test_rejection_preserves_files(tmp_path):
    data=dict(sch=b"a",brd=b"b")
    dest=tmp_path/"out"
    with pytest.raises(ValueError):
        persist(dest,data,lambda d:False)
    assert list(tmp_path.iterdir())==[]
    persist(dest,data,lambda d:d==data)
    with pytest.raises(ValueError):
        persist(dest,dict(sch=b"x",brd=b"y"),lambda d:True)
    assert (dest/"project.sch").read_bytes()==b"a"


def test_native_no_guess():
    sch={"components":[dict(designator="R",footprint="R0603",pinCount=2)],
         "netlist":{"nets":{n:[dict(designator="R",pinNumber=i)] for i,n in enumerate("AB",1)}}}
    board=dict(components=[],vias=[],pads=[],lines=[
        dict(layer=1,net=n,startX=x,startY=y,endX=x+7,endY=y+4)
        for n,x in [("A",0),("B",59.32)] for y in [10,20]])
    with pytest.raises(Exception,match="ambiguous placement"):
        native.locate(sch,board)
    with pytest.raises(Exception,match="isolated gap"):
        native.plan_layers(board,{"detailed":{"violations":[]}})


def test_revert_scopes_ids(tmp_path,monkeypatch):
    base={k:[] for k in ("components","lines","pads","vias","outline","netNames")}
    base["lines"]=[dict(primitiveId="keep")]
    class Session:
        def pcb_read(self):
            return base
    def invoke(tk,name,body,**kw):
        assert name=="remove_layers" and kw==dict(lines=["new"],vias=["via"])
        return dict(saved=True,barriers={"persist":{"ok":True}})
    monkeypatch.setattr(native,"invoke",invoke)
    native.revert(Session(),tmp_path,base,dict(lines=["new"],viaIds=["via"]))
    assert read(tmp_path/"undone.json")==base


def test_reconciliation_requires_full_assignment(monkeypatch):
    import reconcile
    # A pair of value-specific parts swapped within one package.
    info={"X":resistor("1k","2.2KOHM"),"Y":resistor("2.2k","1KOHM")}
    inventory=stock(info)
    monkeypatch.setattr(reconcile,"parse_pair",lambda d:d)
    monkeypatch.setattr(reconcile,"serial",lambda d:d)
    monkeypatch.setattr(reconcile,"refs",lambda d:d)
    monkeypatch.setattr(reconcile,"first",lambda d,c,i:dict(findings=infer(d,dict(weak=[]),i)[0]))
    def apply(d,ops):
        for _,r,v in ops.values():
            d[r]["value"]=v
    monkeypatch.setattr(reconcile,"apply",apply)
    valid=reconcile.analyze(info,None,inventory)
    assert valid["reconciled"] and valid["findings"]["common:X"][2]=="2.2k"
    info["X"]["device"]="10KOHM"
    assert not reconcile.analyze(info,None,inventory).get("reconciled")


def test_native_summary():
    cases=read(HERE/"native.json")
    assert [r["joint"] for r in cases]==[False,True]
    for r in cases:
        assert r["drc"]==[0,1,0,2,0,0] and r["vias"]==2 and r["layers"]==[1,2]
        assert r["reopened"] and r["originalUnchanged"] and r["unselectedUnchanged"]
        assert not r["releaseReady"] and sum(r["erc"].values())==3
