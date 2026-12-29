"""Offline checks only. No model, network, or trial-candidate data required."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from copy import deepcopy
import json
import pytest


spec = spec_from_file_location("nominal_sources", Path(__file__).with_name("fresh_nominal.py"))
m = module_from_spec(spec)
spec.loader.exec_module(m)


@pytest.fixture(scope="module", autouse=True)
def historical_index():
    # Recompute both pinned ledgers once before the offline checks, never share
    # their mutable sets or board signatures between independent selections.
    layouts, used = m.layouts(), m.history()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(m, "layouts", lambda: deepcopy(layouts))
        patch.setattr(m, "history", lambda: deepcopy(used))
        yield


@pytest.fixture(scope="module")
def cohort():
    return m.projects()


def test_previous_main_and_supplement_excluded(cohort):
    used = m.history()
    owners = m.historical_owners(used)
    assert len(owners) == 3587
    assert [len(used[k]) for k in ("repositories", "revisions", "files")] == [6130, 4659, 12558]
    assert len(cohort) == 12
    assert len({r["repo"].lower().split("/")[0] for r in cohort}) == 12
    for row in cohort:
        assert row["repo"].lower().split("/")[0] not in owners
        assert row["commit"] not in used["revisions"]
        assert not {blob["sha256"] for blob in row["files"].values()} & used["files"]
        assert not used["aliases"] & (m.aliases(row["repo"]) | m.aliases(row["stem"]))
        m.prev.exclude(used, row)


def test_signatures_and_target_ranges(cohort):
    prior = m.layouts()
    assert len(prior) == 186
    assert len(m.EXTRA) == 7
    for old in m.EXTRA.values():
        board, = [h for path, h in old["inventory"].items() if path.endswith(".brd")]
        assert prior[board] == old["patterns"]
    for row in cohort:
        s = row["structure"]
        assert 4 <= s["eligible"] <= s["rcRefs"] <= 30
        assert 4 <= s["passives"] <= 56 and s["connectedRefs"] <= 64
        assert 0 <= s["orderEligible"] <= min(s["orderAny"], s["eligible"])
        assert 0 <= s["templateFree"] <= min(s["strictPeer"], s["noClass"])
        assert row["strictSlots"] == min(4, s["templateFree"])
        assert 0 <= row["throughSlots"] <= 4
        for sig in prior.values():
            assert all(sig[k] != row["patterns"][k] for k in ("layout", "wiring"))
        prior[row["files"]["brd"]["sha256"]] = row["patterns"]


def test_all_screened_names_and_files_preserved():
    pool = json.loads(m.MANIFEST.read_bytes())["selection"]
    before = m.history()
    after = m.exclusions()
    assert len(pool["inventory"]) == pool["checked"] == len(pool["candidates"])
    assert after["repositories"] - before["repositories"] == set(pool["inventory"])
    assert all(r["commit"] in after["revisions"] for r in pool["candidates"] if r["commit"])
    assert all(h in after["files"] for files in pool["inventory"].values() for h in files.values())


def test_order_is_deterministic(cohort):
    pool = json.loads(m.MANIFEST.read_bytes())["selection"]["candidates"]
    rows = m.select(m.history(), reversed(pool))
    assert [r["repo"] for r in rows] == [r["repo"] for r in cohort]
    sample = dict.fromkeys(m.RANK, 0)
    sample["repo"] = "example/board"
    assert m.order(dict(sample, assembly={"path": "BOM.csv"})) < m.order(dict(sample, templateFree=4))
    assert m.order(dict(sample, eligible=5)) < m.order(dict(sample, eligible=14))
    assert m.order(dict(sample, orderEligible=1)) > m.order(dict(sample, templateFree=2))
    assert m.order(dict(sample, templateFree=1)) < m.order(dict(sample, passiveMPN=20))


def test_repeat_layout_rejected(cohort):
    pool = deepcopy(json.loads(m.MANIFEST.read_bytes())["selection"]["candidates"])
    rows = [x for x in pool if x["repo"] in {r["repo"] for r in cohort}]
    rows[-1]["patterns"]["wiring"] = rows[0]["patterns"]["wiring"]
    with pytest.raises(ValueError, match="not enough"):
        m.select(m.history(), rows)


def test_corrupt_copy_and_download_rejected(monkeypatch, cohort, tmp_path):
    with pytest.raises(ValueError, match="changed EAGLE"):
        m.verify(cohort[0], {"brd": b"changed", "sch": b"changed"})
    monkeypatch.setattr(m, "raw_file", lambda *_: b"changed")
    with pytest.raises(ValueError, match="changed upstream"):
        m.fetch(tmp_path)
    assert not list(tmp_path.iterdir())


def test_supply_derivative_detected_without_matching_names(cohort):
    pool = deepcopy(json.loads(m.MANIFEST.read_bytes())["selection"]["candidates"])
    chosen = {r["repo"] for r in cohort}
    rows = [x for x in pool if x["repo"] in chosen]
    rows[0]["patterns"]["layout"] = next(iter(m.EXTRA.values()))["patterns"]["layout"]
    with pytest.raises(ValueError, match="not enough"):
        m.select(m.history(), rows)


def test_prior_assembly_designs_excluded():
    before = m.history()
    assert set(k.lower() for k in m.EXTRA) <= before["repositories"]
    assert all(row["commit"] in before["revisions"] for row in m.EXTRA.values())
    assert all(digest in before["files"] for row in m.EXTRA.values()
               for digest in row["inventory"].values())


def test_assembly_is_optional_and_checked(cohort, tmp_path):
    records = [row for row in cohort if row.get("assembly")]
    assert len(records) == 2
    for row in records:
        root = tmp_path / row["id"]
        root.mkdir()
        (root / "assembly.csv").write_bytes(b"corrupt file")
        with pytest.raises(ValueError, match="changed production file"):
            m.read_assembly(tmp_path, row)


def test_blind_import_excludes_csv(monkeypatch, tmp_path):
    # The blind solver cannot receive an assembly table from read_pairs.
    row = {"id": "test"}
    folder = tmp_path / "test"
    folder.mkdir()
    (folder / "assembly.csv").write_bytes(b"never attach to solver")
    for ext in m.KINDS:
        (folder / ("board." + ext)).write_bytes(ext.encode())
    monkeypatch.setattr(m, "projects", lambda: [row])
    monkeypatch.setattr(m, "verify", lambda *args: None)
    assert m.read_pairs(tmp_path) == {"test": {k: k.encode() for k in m.KINDS}}
