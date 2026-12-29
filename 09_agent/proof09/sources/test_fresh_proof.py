"""Single-designator structural conversion and manufacturing evidence failures."""
from copy import deepcopy
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]
import fresh_proof as f
from partlist import normalize
from advance09.assembly import bom

HEADER = "Part;Value;Device;Package;Description;SPICEPREFIX;MPN"


def test_already_supported_bytes_are_identical():
    raw = b'Qty;Value;Package;Parts;Description\r\n1;10k;R0603;R1;resistor\r\n'
    assert normalize(raw) is raw
    assert bom.load(normalize(raw))["R1"]["q"] == 10000
    book = b"PK\x03\x04abc"
    assert normalize(book) is book


def test_semicolon_notes_and_conflicts():
    raw = (HEADER + '\nR1;10k;R-DEV;R0603;"DNP, optional";R;\n'
           'C1;100nF;C-DEV;C0603;two;C;\nC1;22n;C-DEV;C0603;three;C;\n').encode()
    records = bom.load(normalize(raw))
    assert records["R1"]["dnp"] and records["R1"]["q"] is None
    assert "duplicate" in records["C1"]["conflicts"]


def test_fixed_width_extra_column():
    line = "{:<6}{:<10}{:<11}{:<10}{:<20}{}"
    src = ["Partlist exported from project.sch", "",
           line.format("Part", "Value", "Device", "Package", "Description", "SPICEPREFIX"),
           line.format("C4", "100nF", "C-DEV", "C0603", "bypass, rated", "C")]
    normalized = normalize("\n".join(src).encode())
    assert b"SPICEPREFIX" in normalized and b'"bypass, rated"' in normalized
    assert bom.load(normalized)["C4"]["q"] == 100000


@pytest.mark.parametrize("bad", [
    HEADER + "\nR1,R2;10k;R-DEV;R0603;one;R;\n",
    HEADER + "\nR1-R3;10k;R-DEV;R0603;one;R;\n",
    HEADER + "\nR1;10k;R-DEV;R0603;one;R\n",
    HEADER + ";Ref\nR1;10k;R-DEV;R0603;one;R;;R2\n",
    "Part Value  Device Package Description\nR1000X  10k R1     R0603   extra",
    "R2;3k;R-DEV;R0603;one;R;\n" + HEADER + "\nR1;10k;R-DEV;R0603;one;R;\n",
])
def test_partlist_refuses_to_guess(bad):
    with pytest.raises(ValueError):
        normalize(bad.encode())


@pytest.fixture(scope="module")
def cohort():
    return f.projects()


def test_inventory(cohort):
    assert len(cohort) == len({r["repo"].split("/")[0].casefold() for r in cohort}) == 12
    for key in ("layout", "wiring"):
        assert len({r["patterns"][key] for r in cohort}) == 12
    assert all(4 <= r["structure"]["eligible"] <= 120 for r in cohort)
    assert any(r["placement"] for r in cohort)
    assert any("container" not in r["manufacturing"] for r in cohort)


def test_nested_cam_and_existing_local_file(tmp_path, cohort):
    row = deepcopy(next(r for r in cohort if "container" in r["manufacturing"] and r["placement"]))
    proof = row["manufacturing"]["proofs"][0]
    container = row["manufacturing"]["container"]
    stream = BytesIO()
    with ZipFile(stream, "w") as z:
        for entry in [proof, row["assembly"], *row["placement"].values()]:
            raw = entry["path"].encode()
            entry["sha256"] = f.digest(raw)
            z.writestr(entry["path"], raw)
    container["sha256"] = f.digest(stream.getvalue())
    out = BytesIO()
    with ZipFile(out, "w") as z:
        z.comment = row["commit"].encode()
        z.writestr("root/" + container["path"], stream.getvalue())
        for drawing in row["files"].values():
            drawing["sha256"] = f.digest(b"board")
            z.writestr("root/" + drawing["path"], b"board")
    bundle = f.members(row, out.getvalue())
    assert set(bundle) == {k for k, _ in f.entries(row)}
    assert f.save_verified(tmp_path, row, bundle, False) == len(bundle)
    dst = tmp_path / row["id"] / f.assembly_name(row)
    dst.write_bytes(b"existing")
    with pytest.raises(ValueError, match="local file differs"):
        f.save_verified(tmp_path, row, bundle, False)
    assert dst.read_bytes() == b"existing"
    proof["sha256"] = "2" * 64
    with pytest.raises(ValueError, match="unexpected content"):
        f.members(row, out.getvalue())
    row["assembly"]["url"] += "/other"
    with pytest.raises(ValueError, match="unbound"):
        f.verify_links(row)
