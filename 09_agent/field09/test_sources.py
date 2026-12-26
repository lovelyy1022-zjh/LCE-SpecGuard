"""Offline provenance tests. No network or automatic acquisition of board files."""
from copy import deepcopy
import json
from pathlib import Path
import socket

import pytest
import sources

LOCAL = Path(__file__).resolve().parents[2] / "artifacts" / "field09" / "sources"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("unexpected network")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)
    monkeypatch.setattr(sources, "urlopen", deny)


def test_fixed_public_manifest():
    data = json.loads(sources.SOURCES.read_bytes())
    assert len(data["history"]["manifests"]) == 11
    counts = data["history"]["uniqueCounts"]
    assert (counts["repositories"], counts["revisions"], counts["files"]) == (80, 86, 171)
    rows = sources.projects()
    assert len(rows) == 10
    assert len({x["repo"] for x in rows}) == 10
    assert len({f["sha256"] for x in rows for f in x["files"].values()}) == 20
    for row in rows:
        assert row["structure"]["icRefs"] and row["structure"]["rcRefs"] >= 4
        assert len(row["commit"]) == 40
        for name in ("notice", "readme"):
            notice = row["license"][name]
            assert notice["url"].startswith(f'https://github.com/{row["repo"]}/blob/{row["commit"]}/')
            assert len(notice["sha256"]) == 64
        assert row["license"]["id"] == (
            "CC-BY-SA-4.0" if row["repo"].startswith("sparkfun/") else "CC-BY-SA-3.0")


def test_exclude_variants_without_inspecting_netlists():
    old, _ = sources.history()
    for repo, stem, rev, files in [
        ("SPARKFUN/QWIIC_BUTTON", "Other", "no", ["x"]),
        ("new/board", "Hardware/Adafruit-PowerBoost-500-Basic-PCB", "no", ["x"]),
        ("new/AS7341-rev-B", "Different", "no", ["x"]),
        ("new/board", "Different", next(iter(old["revisions"])), ["x"]),
        ("new/board", "Different", "no", ["x", next(iter(old["files"]))]),
    ]:
        snapshot = deepcopy(old)
        with pytest.raises(ValueError, match="overlap"):
            sources.exclude(old, repo, stem, rev, files)
        assert old == snapshot


def test_reject_unexpected_origin_and_xml():
    with pytest.raises(ValueError):
        sources.raw_file("other/board", "a"*40, "test.sch")
    with pytest.raises(ValueError):
        sources.raw_file("sparkfun/test", "main", "test.brd")
    with pytest.raises(ValueError):
        sources.raw_file("sparkfun/test", "a"*40, "../file")
    with pytest.raises(ValueError):
        sources.structural({"sch": b'<!ENTITY example "value">', "brd": b"<eagle/>"})
    with pytest.raises(ValueError):
        sources.structural({"sch": b"<eagle><drawing><schematic/></drawing></eagle>",
                            "brd": b"<eagle><drawing><board/></drawing></eagle>"})


@pytest.mark.skipif(not LOCAL.exists(), reason="optional local source copies")
def test_verify_bytes_and_reject_changed_input(monkeypatch):
    assert len(sources.read_pairs(LOCAL)) == 10
    original = Path.read_bytes
    target = LOCAL / "p01" / "board.brd"
    monkeypatch.setattr(Path, "read_bytes", lambda p: original(p) + (b" " if p == target else b""))
    with pytest.raises(ValueError, match="bytes changed"):
        sources.read_pairs(LOCAL)
