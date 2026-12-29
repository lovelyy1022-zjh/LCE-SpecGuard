"""Small offline EAGLE pairs. Exercise the real scanner, writer and reverse delta."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import evidence_proof as ev
from staged_repair import modify, attempt, validate_local


def example(left="100", right="100", *, model="GENERIC", pkg="RES-0603", number="", contact=True):
    lands = ('<smd name="1" x="-0.85" y="0" layer="1" dx="1.1" dy="1"/>'
             '<smd name="2" x="0.85" y="0" layer="1" dx="1.1" dy="1"/>')
    packages = f'<packages><package name="{pkg}">{lands}</package></packages>'
    gate = '<gates><gate name="g" symbol="A"/></gates>'
    metadata = (f'<technologies><technology><attribute name="MANUFACTURER_PART_NUMBER" value="{number}"/>'
                '</technology></technologies>') if number else ""
    links = ''.join(f'<connect gate="g" pin="{pad}" pad="{pad}"/>' for pad in ("1", "2"))
    device = f'<device name="" package="{pkg}"><connects>{links}</connects>{metadata}</device>'
    pins = ''.join(f'<pin name="{pad}" direction="pas"/>' for pad in ("1", "2"))
    symbols = f'<symbols><symbol name="A">{pins}</symbol></symbols>'
    lib = (f'<libraries><library name="L">{packages}{symbols}<devicesets>'
           f'<deviceset name="{model}" prefix="R" uservalue="yes">{gate}<devices>{device}</devices>'
           '</deviceset></devicesets></library></libraries>')
    nets, signals = "", ""
    for pad, net in (("1", "A"), ("2", "B")):
        nets += f'<net name="{net}"><segment><pinref part="R1" gate="g" pin="{pad}"/></segment></net>'
        link = f'<contactref element="R1" pad="{pad}"/>' if pad == "1" or contact else ""
        signals += f'<signal name="{net}">{link}</signal>'
    part = f'<part name="R1" library="L" deviceset="{model}" device="" value="{left}"/>'
    element = f'<element name="R1" library="L" package="{pkg}" value="{right}" x="3" y="5"/>'
    return dict(sch=(f'<eagle><drawing><schematic>{lib}<parts>{part}</parts><sheets><sheet>'
                     f'<instances><instance part="R1" gate="g" x="1" y="2"/></instances><nets>{nets}</nets></sheet></sheets></schematic></drawing></eagle>').encode(),
                brd=(f'<eagle><drawing><board><libraries><library name="L">{packages}</library></libraries>'
                     f'<elements>{element}</elements><signals>{signals}</signals></board></drawing></eagle>').encode())


BILL = b'Qty,Value,Package,Parts\n1,2k,0603,R1\n'
ROUNDED = b'Parts;Value;Package;MPN;SupplierPart\nR1;2k;chip;1,23457E+11;101-123456789012\n'


@pytest.mark.parametrize("left,right,site", [("100", "100", "common:R1"), ("2k", "100", "value:R1")])
def test_repair_saved_and_reversed(tmp_path, left, right, site):
    pair = example(left, right)
    bill = ev.load(BILL)
    first = ev.audit(pair, bill)
    assert first["arbitration"] == {"R1": "physical package"}
    assert first["alerts"] == [site] and ev.numeric(first["values"][site], "R") == 2000
    saved, event = modify(tmp_path/"good", pair, first["values"])
    assert event["kept"]
    final = ev.audit(saved, bill)
    assert not final["alerts"] and not final["holds"]
    assert not ev.untouched(saved, final, bill, [site])
    altered = dict(saved, brd=saved["brd"].replace(b'y="5"', b'y="7"'))
    old, event = attempt(tmp_path/"bad", pair, first["values"], lambda: altered, validate_local)
    assert old == pair == example(left, right) and not event["kept"]


def test_supported_side_never_overwritten():
    report = ev.audit(example("100", "2k"), ev.load(BILL))
    assert report["alerts"] == ["value:R1"] and not report["values"]
    assert "split" in report["holds"]


@pytest.mark.parametrize("fault", ["one-land", "different-pitch", "wrong-size", "wrong-class",
                                   "bad-net", "extra-copper", "other-gate", "wrong-model",
                                   "power-symbol", "missing-instance", "different-urn"])
def test_package_vetoes(fault):
    raw = BILL
    pair = example(contact=fault != "bad-net")
    if fault == "one-land":
        pair["sch"] = pair["sch"].replace(b'<smd name="1"', b'<placeholder name="1"')
    if fault == "different-pitch":
        pair["brd"] = pair["brd"].replace(b'0.85', b'0.81')
    if fault == "wrong-class":
        raw = raw.replace(b"0603", b"C0603")
    if fault == "wrong-size":
        raw = raw.replace(b"0603", b"0402")
    if fault == "extra-copper":
        pair["brd"] = pair["brd"].replace(b'</package>', b'<polygon layer="1"/></package>')
    if fault == "other-gate":
        pair["sch"] = pair["sch"].replace(b'gate name="g"', b'gate name="other"')
    if fault == "wrong-model":
        raw = raw.replace(b'Parts\n', b'Parts,Device\n').replace(b'R1\n', b'R1,Other\n')
    if fault == "power-symbol":
        pair["sch"] = pair["sch"].replace(b'direction="pas"', b'direction="pwr"')
    if fault == "missing-instance":
        pair["sch"] = pair["sch"].replace(b'instance part="R1"', b'instance part="R2"')
    if fault == "different-urn":
        pair["brd"] = pair["brd"].replace(b'library name="L"', b'library name="L" urn="stale"')
    report = ev.audit(pair, ev.load(raw))
    assert report["holds"] and not report["values"] and not report["arbitration"]


def test_rounded_identifier_supported_and_isolated(tmp_path):
    pair = example(model="123456789012", pkg="chip", number="123456789012")
    bill = ev.load(ROUNDED)
    assert bill["R1"]["conflicts"] == ["multiple_mpn"]
    initial = ev.audit(pair, bill)
    assert initial["arbitration"] == {"R1": "corroborated identifier"}
    saved, event = modify(tmp_path/"round", pair, initial["values"])
    assert event["kept"]
    final = ev.audit(saved, bill)
    assert not final["holds"] and not ev.untouched(saved, final, bill, ["common:R1"])
    assert "unverified assembly identity" in ev.untouched(saved, final, bill, ["lost:R1"])
    assert bill == ev.load(ROUNDED)


@pytest.mark.parametrize("code,supplier,number", [
    ("1,23457E+11", "101-123456789013", "123456789012"),
    ("1,23457E+11", "101-123456789012", "123456789011"),
    ("1,23457E+11", "101-123456789012", ""),
    ("1,24457E+11", "101-123456789012", "123456789012"),
    ("1,23E+11", "101-123456789012", "123456789012"),
])
def test_rounding_or_identifier_alone_never_enough(code, supplier, number):
    data = ROUNDED.replace(b"1,23457E+11", code.encode()).replace(b"101-123456789012", supplier.encode())
    pair = example(model="123456789012", pkg="chip", number=number)
    report = ev.audit(pair, ev.load(data))
    assert "conflict" in report["holds"] and not report["values"]


@pytest.mark.parametrize("line", [b"C8;1u;0805;ABC,XYZ;", b"C8;;0805;;", b"C8;1u;0805;8,85012E+11;"])
def test_missing_does_not_depend_on_supported_value(line):
    pair = example("2k", "2k", model="123456789012", pkg="chip", number="123456789012")
    bill = ev.load(ROUNDED + line + b"\n")
    result = ev.audit(pair, bill)
    assert result["population"] == {"C8": [0, 0]} and result["alerts"] == ["lost:C8"]
    assert "population disagreement" in result["holds"]
    assert result["rows"]["C8"]["barriers"]
    result.update(population={}, holds=[], alerts=[])
    assert {"population disagreement", "inventory drift"} <= ev.untouched(pair, result, bill, [])


@pytest.mark.parametrize("n,m", [(0, 0), (1, 0), (0, 1), (2, 1), (1, 2), (2, 2)])
def test_independent_multiplicity(n, m):
    pair = example()
    for side, count, tag in (("sch", n, "part"), ("brd", m, "element")):
        end = f'</{tag}s>'.encode()
        pair[side] = pair[side].replace(end, f'<{tag} name="C8"/>'.encode()*count + end)
    bill = ev.load(BILL + b"1,10n,0805,C8\n")
    assert ev.population(pair, bill) == {"C8": [n, m]}
    bill["C8"].update(conflicts=["not_fitted"], dnp=True)
    assert bool(ev.population(pair, bill)) == bool(n or m)
    bill["C8"]["conflicts"].append("multiple_mpn")
    assert ev.population(pair, bill) == {"C8": [n, m]}


def test_value_dispute_preserves_other_work(tmp_path):
    raw = BILL + b'1,20n,0603,C8\n1,30n,0603,C8\n'
    bill = ev.load(raw)
    pair = example()
    decision = ev.audit(pair, bill)
    assert set(decision["values"]) == {"common:R1"}
    assert decision["population"] == {"C8": [0, 0]}
    changed, step = modify(tmp_path/"separate", pair, decision["values"])
    assert step["kept"]
    pending = ev.audit(changed, bill)
    assert pending["rows"]["R1"]["state"] == "matched"
    assert "population disagreement" in pending["holds"]
    assert "population disagreement" in ev.untouched(changed, pending, bill, step["actions"])


def test_order_code_is_not_a_repair_authorization():
    number = "RESORDER12345"
    raw = f"Parts,Value,MPN,Package\nR1,{number},{number},chip\n".encode()
    state = example(number, number, model=number, pkg="chip", number=number)
    bill = ev.load(raw)
    record = ev.audit(state, bill)
    assert not record["holds"] and record["arbitration"] == {"R1": "exact ordering code"}
    assert not ev.untouched(state, record, bill, [])
    for action in ("common", "lost", "value"):
        assert "unsupported marking change" in ev.untouched(state, record, bill, [action+":R1"])
    changed = example(number, "2k", model=number, pkg="chip", number=number)
    verdict = ev.audit(changed, bill)
    assert verdict["holds"] and not verdict["values"]
