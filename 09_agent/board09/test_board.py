import pytest

from board_scan import (HERE, scan, slices, transaction, changed, verify, parse, pack)
from trial_board import (create, LOCK, load, sources, manifest, canonical, question, sha)
from fixtures_board import item, cases, oracle
from score_board import row
from native_board import plan_native, BoardToolkit


def feed(nodes="A"):
    return dict(rails={"VIN":5,"GND":0},loads={n:1 for n in nodes},
        parts={"R"+n:dict(kind="R",package="1206",nodes=["VIN",n],value=10,tol=.01) for n in nodes},
        checks={n:dict(mode="volts",node=n,min=3.5,max=4.5) for n in nodes},
        stock={"normal":item("R",1,"1206")})


def test_allocation():
    b = feed("AB")
    assert scan(b)["selected"]=={"RA":"normal","RB":"normal"}
    b["stock"]["normal"]["stock"]=1
    assert scan(b)["action"]=="manual"
    assert scan(feed("ABC"))["action"]=="manual"


def test_priorities_and_ties():
    b = feed()
    b["stock"]["cheap"]=item("R",1.2,"1206",0)
    assert scan(b)["selected"]=={"RA":"normal"}
    b["stock"]["cheap"]["value"]=1
    assert scan(b)["selected"]=={"RA":"cheap"}
    b["stock"]["cheap"].update(cost=1,stock=9)
    assert scan(b)["selected"]=={"RA":"normal"}
    b["stock"]["cheap"]["stock"]=12
    assert scan(b)["action"]=="ambiguous" and "selected" not in scan(b)


@pytest.mark.parametrize("conflict",[dict(package="0603"),dict(kind="C"),dict(stock=0),
                                     dict(tol=.05),dict(rating=.1)])
def test_rejections(conflict):
    b = feed()
    b["parts"]["RA"].update(maxTol=.02,requiredRating=2)
    b["stock"]["normal"]["rating"]=3
    assert scan(b)["action"]=="repair"
    b["stock"]["normal"].update(conflict)
    assert scan(b)["action"]=="manual"


def test_uncovered_and_locked():
    b = feed("AB")
    del b["checks"]["B"]
    assert scan(b)["uncovered"]==["RB"] and scan(b)["action"]=="manual"
    b["parts"]["RA"]["value"]=1
    assert scan(b)["action"]=="partial"
    b["parts"]["RB"]["nodes"]=["A","B"]
    assert len(list(slices(b)))==1
    b = feed()
    b["parts"]["RA"]["locked"]=True
    assert scan(b)["action"]=="manual"


def test_abort_and_no_collateral(tmp_path):
    src,dst = tmp_path/"source",tmp_path/"out"
    raw = pack(feed())
    src.write_bytes(raw)
    def failure(board,after,edits):
        after["rails"]["VIN"]=4.98
        verify(board,after,edits)
    with pytest.raises(ValueError,match="collateral"):
        transaction(src,dst,failure)
    assert src.read_bytes()==raw and not dst.exists()
    transaction(src,dst)
    assert scan(load(dst/"board.json"))["action"]=="clean"
    with pytest.raises(ValueError,match="fresh"):
        transaction(src,dst)
    assert src.read_bytes()==raw


def test_safe_copy(tmp_path):
    src,dst = tmp_path/"source",tmp_path/"out"
    src.write_bytes(b" "+pack(changed(feed(),{"RA":"normal"})))
    assert transaction(src,dst)["action"]=="clean"
    assert src.read_bytes()==(dst/"board.json").read_bytes()


def test_frozen_inputs_and_oracle(tmp_path):
    from post_trial import post_trial
    labels = create(tmp_path/"cases")
    frozen = load(LOCK)
    assert post_trial(frozen["code"])==sources() and frozen["labels"]==canonical(labels)
    assert frozen["inputs"]==manifest(tmp_path/"cases")
    assert sha(LOCK)==load(HERE/"paired.json")["freeze"]
    for k,(b,key) in cases().items():
        assert canonical(question(b))==frozen["tasks"][k]["requestHash"]
        assert oracle(b,key)==set(key["faults"].values())==set(scan(b)["failed"])


def test_compensating_edit_is_not_exact():
    r = row("board",["R1"],["X"],["C1"],True,["X"])
    assert r["functional"] and not r["strict"] and r["positionHits"]==0


def test_native_plan_and_mismatched_part():
    components,nets = [],{}
    for ref,a,b,value,code in [("R11","VIN","VA","4.7k","4701"),("R12","VA","GND","22k","4701"),
                               ("R13","VIN","VB","1k","5101"),("R14","VB","GND","5.1k","5101")]:
        components.append(dict(designator=ref,value=value,componentName="0603WAF"+code+"T5E"))
        for pin,net in enumerate((a,b),1):
            nets.setdefault(net,[]).append(dict(designator=ref,pinNumber=pin))
    obj = dict(components=components,netlist={"nets":nets})
    report,ops = plan_native(obj)
    assert report["selected"]=={"R12":"4.7k","R13":"5.1k"}
    assert len(ops)==2
    components[1]["componentName"]=components[-1]["componentName"]
    with pytest.raises(ValueError,match="part replacement"):
        plan_native(obj)


def test_editor_guard():
    class Fake:
        session = None
        project_id = "fixture"
        def invoke(self,*args):
            return self.info
    fake = Fake()
    fake.cli = fake
    for fake.info in [dict(id="other",name="SpecGuard-Board-new"),dict(id="fixture",name="live")]:
        with pytest.raises(ValueError,match="isolated"):
            BoardToolkit.guard(fake)


def test_recorded_coverage():
    doc = load(HERE/"real.json")
    assert sum(t["passives"]-t["covered"] for t in doc["inventory"])==doc["unassessed"]==21
    assert doc["outsideEdits"]==doc["outsideFlags"]==0
    assert doc["all"]["strict"]==doc["exactOriginal"]==27
    native = load(HERE/"native.json")
    assert native["verifiedRepair"] and not native["releaseReady"]
    assert native["ercUnchanged"] and native["matchedPads"]==8
    assert native["rollbackVerified"] and native["sameResultOnFreshProject"]


def test_eagle_postcheck_rejects_unrelated_drift(tmp_path,monkeypatch):
    import eagle_board as eagle
    raw = dict(sch=b'''<eagle><schematic><libraries><library name="lib"><devicesets>
    <deviceset name="R"><devices><device name="x" package="1206"><connects>
    <connect pin="1" pad="1"/><connect pin="2" pad="2"/></connects></device></devices>
    </deviceset></devicesets></library></libraries>
    <parts><part name="R90" library="lib" deviceset="R" device="x" value="0.4"/></parts>
    <nets><net name="VIN+"><pinref part="R90" pin="1"/></net>
    <net name="VIN-"><pinref part="R90" pin="2"/></net></nets></schematic></eagle>''',
    brd=b'''<eagle><elements><element name="R90" package="1206" value="0.4" x="3"/></elements>
    <signals><signal name="VIN+"><contactref element="R90" pad="1"/></signal>
    <signal name="VIN-"><contactref element="R90" pad="2"/></signal></signals></eagle>''')
    report,_ = eagle.repair_pair(raw,tmp_path/"good")
    assert list(report["selected"])==["R90"]
    original_write = eagle.write_pair
    def corrupt(stage,data):
        original_write(stage,dict(data,brd=data["brd"].replace(b'x="3"',b'x="7"')))
    monkeypatch.setattr(eagle,"write_pair",corrupt)
    with pytest.raises(ValueError,match="unselected byte change"):
        eagle.repair_pair(raw,tmp_path/"reject")
    assert not (tmp_path/"reject").exists() and b'x="3"' in raw["brd"]
