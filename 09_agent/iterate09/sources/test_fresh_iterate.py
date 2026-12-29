"""Offline metadata audit and synthetic archive failures, without the scoring machinery."""
from copy import deepcopy
from functools import lru_cache
from io import BytesIO
from pathlib import Path
import sys
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fresh_iterate as f

rows = lru_cache(maxsize=1)(f.projects)


def test_unique_projects():
    cohort = rows()
    assert len(cohort) == len({r["repo"].split("/")[0].lower() for r in cohort}) == 12
    for k in ("layout", "wiring"):
        assert len({r["patterns"][k] for r in cohort}) == len(cohort)
    assert all(4 <= r["structure"]["eligible"] <= 120 for r in cohort)


@pytest.mark.parametrize("mode", ("rev", "stem", "cam", "side", "hash"))
def test_bad_evidence(mode):
    row = deepcopy(rows()[0])
    if mode == "rev":
        row["commit"] = "f" * 40
    elif mode == "stem":
        row["files"]["brd"]["path"] = "old.brd"
    elif mode == "cam":
        row["assembly"]["path"] = "other-v1.csv"
    elif mode == "side":
        row["placement"]["unknown"] = row["assembly"]
    else:
        row["assembly"]["sha256"] = "damaged"
    with pytest.raises(ValueError):
        f.verify_links(row)


def test_empty_placement_and_changed_assembly(tmp_path):
    row = deepcopy(next(r for r in rows() if not r["placement"]))
    assert f.read_placements(tmp_path, row) == {}
    folder = tmp_path / row["id"]
    folder.mkdir()
    (folder / f.assembly_name(row)).write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="source bytes"):
        f.read_assembly(tmp_path, row)


def test_commit_and_member_digests():
    row = deepcopy(rows()[0])
    files = {}
    for name, item in f.entries(row):
        files[name] = name.encode()
        item["sha256"] = f.digest(files[name])

    for item in row["manufacturing"]["proofs"]:
        if item["path"] in {v["path"] for _, v in f.entries(row)}:
            item["sha256"] = next(v["sha256"] for _, v in f.entries(row) if v["path"] == item["path"])
        else:
            item["sha256"] = f.digest(b"proof")

    def archive(pin, wrong=False):
        stream = BytesIO()
        with ZipFile(stream, "w") as z:
            z.comment = pin.encode()
            for name, item in f.entries(row):
                z.writestr("root/" + item["path"], b"other" if wrong else files[name])
            for item in row["manufacturing"]["proofs"]:
                if item["path"] not in {v["path"] for _, v in f.entries(row)}:
                    z.writestr("root/" + item["path"], b"proof")
        return stream.getvalue()

    assert f.members(row, archive(row["commit"])) == files
    with pytest.raises(ValueError, match="version"):
        f.members(row, archive("f" * 40))
    with pytest.raises(ValueError, match="content"):
        f.members(row, archive(row["commit"], True))


def test_manufacturing_evidence():
    row = deepcopy(rows()[0])
    row["manufacturing"]["proofs"][0]["url"] += "?v=other"
    with pytest.raises(ValueError, match="link"):
        f.verify_links(row)
    row["manufacturing"]["proofs"].clear()
    with pytest.raises(ValueError, match="manufacturing"):
        f.verify_links(row)
