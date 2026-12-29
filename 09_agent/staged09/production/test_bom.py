"""Standalone regression cases. No production data or injected labels used."""
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bom


def cam(rows):
    fields = ["Qty", "Value", "Device", "Package", "Parts", "Description",
              "MPN", "MANUFACTURER_PART_NUMBER", "PACKAGE", "VALUE", "DNP"]
    widths = [max(map(len, column)) + 1 for column in zip(fields, *rows)]
    body = "\r\n".join("".join(s.ljust(n) for s, n in zip(row, widths)).rstrip()
                       for row in [fields, *rows])
    return ("Assembly partlist\r\n\r\n" + body + "\r\n").encode()


def test_cam_group_and_user_attributes():
    rows = [
        ["2", "100 nF", "GENERIC", "C0603", "C1, C3", "ceramic capacitor",
         "ABC123", "abc123", "0603", "1u", "no"],
        ["1", "", "R_10K", "R0603", "R1", "nominal unspecified",
         "", "", "", "10K", ""],
        ["1", "MCU", "TEST", "QFN", "U$1", "", "", "", "", "", ""],
    ]
    data = bom.load(cam(rows))
    assert data["C1"] == data["C3"] == dict(q=100000, mpn="ABC123", supplier="", package="C0603",
                                            dnp=False, conflicts=[], label="100 nF")
    assert data["R1"]["q"] is None and data["U$1"]["q"] is None
    data["C1"]["conflicts"].append("test")
    assert data["C3"]["conflicts"] == []


def test_cam_conflicts_local():
    rows = [
        ["1", "1k", "R", "R0603", "R1", "", "ABC1", "ABC2", "", "", ""],
        ["1", "4k7", "R", "R0603", "R2", "", "ABC1", "", "0805", "", ""],
        ["1", "10k", "R", "R0603", "R3", "", "", "", "", "", "x"],
        ["1", "0R", "R", "R0603", "R4", "", "", "", "", "", ""],
    ]
    data = bom.load(cam(rows))
    for i, reason in enumerate(["multiple_mpn", "multiple_packages", "not_fitted"], 1):
        assert data[f"R{i}"]["q"] is None
        assert reason in data[f"R{i}"]["conflicts"]
    assert data["R4"]["q"] == 0


@pytest.mark.parametrize("raw, number", [
    ("R:4K7", 4700), ("R:4k7Ω", 4700), ("R:R22", 0.22), ("R:0R", 0), ("R:1.2 MΩ", 1200000),
    ("R:10K 1%", 10000), ("R:22", 22), ("R:1m", None), ("R:4,7 kOhm", 4700),
    ("C:10µF", 10000000), ("C:0.1 μF", 100000), ("C:100nF/25V", 100000),
    ("C:47p", 47), ("C:4n7", 4700), ("C:104", None), ("C:0pF", None),
    ("C:47V", None), ("C:1.0MF", None), ("R:1e3", None), ("R:1,000", None),
    ("R:10k/22k", None), ("R:10nF", None), ("C:GRM188R71H104KA93", None),
])
def test_units(raw, number):
    assert bom.quantity(raw[0], raw[2:]) == number


def test_jlc():
    raw = ('Comment,Designator,Footprint,LCSC Part #\n'
           '1nF,"C10,C11",0603,C12345\n'
           '10K,R1,0805,C54321\n')
    data = bom.load(raw.encode("utf-8-sig"))
    assert list(data) == ["C10", "C11", "R1"]
    assert data["C10"]["q"] == 1000
    assert data["R1"]["supplier"] == "C54321" and data["R1"]["mpn"] == ""


def test_block_duplicates_and_quantity():
    raw = ('Reference;Quantity;Value;DNP\n'
           'R1-R3;3;10k;0\n'
           'R3;1;10k;0\n'
           'C1 C2;1;100n;0\n'
           'C3;1;200n;Yes\n'
           'C4;1;1u;?\n'
           'R5 C5;2;22k;no\n')
    rows = bom.load(raw.encode())
    assert rows["R1"]["q"] == rows["R2"]["q"] == 10000
    assert rows["R3"]["conflicts"] == ["duplicate"]
    assert rows["C1"]["conflicts"] == rows["C2"]["conflicts"] == ["quantity"]
    assert rows["C3"]["dnp"]
    assert rows["R5"]["q"] is rows["C5"]["q"] is None


def test_dnp_on_markings_and_notes():
    raw = ('位号\t元件值\t封装\t备注\n'
           'R1\t4K7\t0603\t不贴\n'
           'C2\t1uF\t0805\tDo not populate\n'
           'R3\t10K DNP\t0603\t\n')
    data = bom.load(raw.encode("gb18030"))
    assert all(item["dnp"] and item["q"] is None for item in data.values())


def test_separate_supplier_code():
    raw = b"Qty,Value,Digi-Key,Parts,MPN\n1,1k,ZZZ-ND,R1,XY1234\n"
    assert bom.load(raw)["R1"]["mpn"] == "XY1234"
    assert bom.load(raw)["R1"]["supplier"] == "ZZZ-ND"


@pytest.mark.parametrize("raw", [
    b"", b"\x00", b"PK\x03\x04", b"Qty,Parts,Parts,Value\n1,R1,R2,100\n",
    b"Designator,Value\n", b"Value\n1k\n", b"Designator,Value\nR1,R2,100\n",
    b"Designator,Value\nR1-R999999,22k\n", b"Designator,Value\n,1k\n",
    b"Qty Value Device Package Parts Description\nbad\n", b"Designator,Value\nR4-9,22k\n",
])
def test_structural_refusal(raw):
    with pytest.raises(ValueError):
        bom.load(raw)


def workbook(extra="", two=False):
    data = BytesIO()
    with ZipFile(data, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst><si><t>Designator</t></si></sst>")
        xml = ('<worksheet><sheetData><row><c r="A1" t="s"><v>0</v></c>'
               '<c r="C1" t="inlineStr"><is><t>Value</t></is></c></row>'
               '<row><c r="A2" t="inlineStr"><is><t>R1</t></is></c>'
               f'<c r="C2">{extra}<v>100</v></c></row></sheetData></worksheet>')
        z.writestr("xl/worksheets/sheet1.xml", xml)
        if two:
            z.writestr("xl/worksheets/sheet2.xml", xml)
    return data.getvalue()


def test_single_sheet_constant_cells_only():
    assert bom.load(workbook())["R1"]["q"] == 100
    for data in [workbook("<f>50+50</f>"), workbook(two=True)]:
        with pytest.raises(ValueError):
            bom.load(data)


def test_additional_blockers():
    raw = ("Qty,Parts,Value,Package,MPN1,MPN2,DNP,Fitted\n"
           "1,R1,10K,R0603,ABC1,ABC2,no,yes\n"
           "1,R2,10K,R0603,A12B|C45D,,no,yes\n"
           "1,R3,10K,C0603,,,no,yes\n"
           "1,R4,10K,0603/0402,,,no,yes\n"
           "1,R5,10K,R0603,,,?,yes\n"
           "1,R6,10K,R0603,,,no,\n"
           "1,R7,10K,R0603,,,no,no\n"
           "1,R8,10K,R0603,,,no,yes\n").encode()
    rows = bom.load(raw)
    for i in range(1, 8):
        assert rows[f"R{i}"]["conflicts"] and rows[f"R{i}"]["q"] is None
    assert rows["R7"]["dnp"]
    assert rows["R8"]["q"] == 10000
