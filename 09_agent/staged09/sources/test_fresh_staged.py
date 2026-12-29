"""Only the frozen source metadata and synthetic bytes, never blind verdicts."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fresh_staged as f


def test_history_and_new_projects():
    rows = f.projects()
    owners = {row["repo"].casefold().split("/")[0] for row in rows}
    assert len(rows) == len(owners) == 12
    assert not owners & f.base.historical_owners(f.history())
    assert all(row["structure"]["eligible"] >= 4 and row["placement"] for row in rows)
    used = f.exclusions()
    assert all(item["sha256"] in used["files"] for row in rows for _, item in f.entries(row))
    assert len(f.layouts()) == 12 + len(f.past_layouts())


def test_changed_topology_or_owner():
    a, b = f.projects()[:2]
    for key in ("layout", "wiring"):
        row = deepcopy(b)
        row["patterns"][key] = a["patterns"][key]
        with pytest.raises(ValueError, match="duplicate layout"):
            f.exclude(row, f.history(), set(), {"first": a["patterns"]})
    with pytest.raises(ValueError, match="owner"):
        f.exclude(a, f.history(), {a["repo"].split("/")[0].casefold()}, {})


@pytest.mark.parametrize("which", ("commit", "file", "assembly", "placement"))
def test_wrong_version_or_stem(which):
    row = f.projects()[0]
    if which == "commit":
        row["commit"] = "f" * 40
    elif which == "file":
        row["files"]["sch"]["path"] = "v1.sch"
    elif which == "assembly":
        row["assembly"]["path"] = "CAMOutputs/Assembly/v2.txt"
    else:
        next(iter(row["placement"].values()))["path"] = "previous/PnP_v2_front.txt"
    with pytest.raises(ValueError):
        f.verify_links(row)


def test_both_sides_and_csv_integrity(tmp_path):
    folder = tmp_path / "p01"
    folder.mkdir()
    front, back, raw = b"first", b"second\n", b"source"
    (folder / "front.txt").write_bytes(front)
    (folder / "back.txt").write_bytes(back)
    (folder / "assembly.txt").write_bytes(raw)
    item = lambda blob: {"sha256": f.digest(blob)}
    row = dict(id="p01", placement=dict(back=item(back), front=item(front)), assembly=item(raw))
    assert f.read_placements(tmp_path, row) == {"front": front, "back": back}
    assert f.read_placement(tmp_path, row) == b"first\nsecond\n"
    assert f.read_assembly(tmp_path, row) == raw
    (folder / "assembly.txt").write_bytes(front)
    (folder / "front.txt").write_bytes(back)
    with pytest.raises(ValueError, match="source bytes"):
        f.read_assembly(tmp_path, row)
    with pytest.raises(ValueError, match="source bytes"):
        f.read_placements(tmp_path, row)


def test_no_replacement_of_existing_source(tmp_path, monkeypatch):
    row = f.projects()[0]
    monkeypatch.setattr(f, "projects", lambda: [row])
    folder = tmp_path / row["id"]
    folder.mkdir()
    path = folder / "board.sch"
    path.write_bytes(b"unrelated")
    with pytest.raises(ValueError, match="source bytes"):
        f.fetch(tmp_path)
    assert path.read_bytes() == b"unrelated"


def test_alternate_archive_retrieval():
    from io import BytesIO
    from zipfile import ZipFile
    import fetch_archive

    row = f.projects()[0]
    payload = {}
    for name, item in f.entries(row):
        payload[name] = name.encode("ascii")
        item["sha256"] = f.digest(payload[name])

    def archive(pin, corrupt=False):
        buf = BytesIO()
        with ZipFile(buf, "w") as z:
            z.comment = pin.encode("ascii")
            for name, item in f.entries(row):
                z.writestr("root/" + item["path"], b"other" if corrupt else payload[name])
        return buf.getvalue()

    assert fetch_archive.members(row, archive(row["commit"])) == payload
    with pytest.raises(ValueError, match="wrong commit"):
        fetch_archive.members(row, archive("0" * 40))
    with pytest.raises(ValueError, match="changed archive member"):
        fetch_archive.members(row, archive(row["commit"], True))
