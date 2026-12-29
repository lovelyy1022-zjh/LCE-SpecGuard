"""End-to-end synthetic pair. No case archive or cloud credentials required."""
import sys
from pathlib import Path
import json
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import staged_repair as stage
import paired_gpt as gpt
from exclusive_vote import chain
from position_scan import package, scan

BILL = b"Qty,Value,Parts,Package\n1,2k,R1,0603\n1,10k,R2,0603\n"


def drawn(open_pad=True, value="100", second="10k"):
    parts = {"R1": value, "R2": second}
    symbols = "".join(f'<part name="{r}" library="l" deviceset="R" device="a" value="{v}"/>'
                      for r, v in parts.items())
    elements = "".join(f'<element name="{r}" library="l" x="{x}" y="2" package="0603" value="{v}"/>'
                       for x, (r, v) in enumerate(parts.items()))
    nets = signals = ""
    for pad, net in (("1", "X"), ("2", "Y")):
        pins = "".join(f'<pinref part="{r}" gate="g" pin="{pad}"/>' for r in parts)
        refs = "".join(f'<contactref element="{r}" pad="{pad}"/>' for r in parts
                       if not (r == "R2" and pad == "1" and open_pad))
        nets += f'<net name="{net}"><segment>{pins}</segment></net>'
        signals += f'<signal name="{net}">{refs}</signal>'
    lib = ('<libraries><library name="l"><devicesets><deviceset name="R"><devices>'
           '<device name="a" package="0603"><connects><connect gate="g" pin="1" pad="1"/>'
           '<connect gate="g" pin="2" pad="2"/></connects></device></devices>'
           '</deviceset></devicesets></library></libraries>')
    return dict(sch=(f'<eagle><drawing><schematic>{lib}<parts>{symbols}</parts><sheets><sheet>'
                     f'<nets>{nets}</nets></sheet></sheets></schematic></drawing></eagle>').encode(),
                brd=(f'<eagle><drawing><board><elements>{elements}</elements><signals>{signals}'
                     '</signals></board></drawing></eagle>').encode())


def test_order_matters(tmp_path):
    pair = drawn()
    a = stage.process(pair, BILL, tmp_path/"a", reverse=True)
    b = stage.process(pair, BILL, tmp_path/"b")
    assert a["edits"] == ["open:R2.1"] and not a["written"]
    assert b["edits"] == ["open:R2.1", "common:R1"] and b["written"]
    assert stage.confirm(tmp_path/"b", pair, BILL) == b
    assert not scan(stage.read(tmp_path/"b"/"accepted"), stage.load(BILL))["alerts"]
    (tmp_path/"b"/"preview"/"board.sch").write_bytes(b"broken")
    with pytest.raises(ValueError, match="drift"):
        stage.confirm(tmp_path/"b", pair, BILL)


def test_unknown_unselected_holds(tmp_path):
    bill = BILL[:BILL.rfind(b"1,10k")]
    r = stage.process(drawn(False), bill, tmp_path/"unknown")
    assert r["edits"] == ["common:R1"] and not r["written"] and "unknown" in r["reasons"]
    assert not stage.process(drawn(False, "2000"), BILL, tmp_path/"ok")["sites"]


def test_reversible_and_corruption(tmp_path):
    state = drawn()
    edits = {"open:R2.1": "X"}
    valid, log = stage.modify(tmp_path/"verified", state, edits)
    assert log["kept"]
    bad = {**valid, "brd": valid["brd"].replace(b'y="2"', b'y="9"', 1)}
    fallback, event = stage.attempt(tmp_path/"bad", state, edits, lambda: bad, stage.validate_local)
    assert fallback is state and not event["kept"]
    assert not stage.modify(tmp_path/"wrong", state, {"open:R2.1": "Y"})[1]["kept"]
    assert state == drawn()


def test_bom_and_placement_binding(tmp_path):
    src = tmp_path/"original"
    pair = stage.gate.snapshot(src, drawn())
    bom = tmp_path/"bom"
    bom.write_bytes(BILL)
    binding = dict(files=stage.stamp(pair), revision="v1", assembly=stage.sha(BILL))
    path = tmp_path/"out"
    with pytest.raises(ValueError):
        stage.review(src, bom, path, dict(binding, assembly="unverified"))
    with pytest.raises(ValueError):
        stage.review(src, bom, path, binding, front=bom)
    assert not path.exists()
    verdict = stage.review(src, bom, path, binding)
    assert verdict["sandboxAccepted"] and not verdict["automaticProductionRelease"]
    with pytest.raises(ValueError):
        stage.review(src, bom, path, binding)
    assert stage.read(src) == pair


def test_conflict_and_package():
    assert package("R0603", "0603") and not package("R0603", "C0603")
    assert not package("0603", "0805")
    x = scan(drawn(False), stage.load(BILL.replace(b"0603", b"0805")))
    assert "conflict" in x["holds"] and not x["values"]


def test_permutations_are_decoded_per_ref():
    data = dict(passives=[[r, "1k", "1k", "R", "0603", ["1", "X", ["X"]]] for r in ("R1", "R2")],
                spans=[], devices=[])
    raw = json.dumps(dict(messages=[dict(content=chain.AUDIT), dict(content=json.dumps(data))])).encode()
    variants = gpt.variants(raw)
    good = [dict(votes=[codes.index("common" if r == "R1" else "clear") for r in order])
            for _, order, codes in variants]
    assert gpt.assess(variants, good)["agreed"] == 2
    assert not gpt.assess(variants, [good[0], None])["valid"]
    assert not gpt.assess(variants, [good[0], {"votes": [False, 1]}])["valid"]
    assert not gpt.assess(variants, 2 * [{"votes": [0, 0]}])["agreed"]
