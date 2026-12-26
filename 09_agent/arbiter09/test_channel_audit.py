"""Synthetic masks and declarations only. No live run, credentials or hardware projects."""
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json

import pytest


spec = spec_from_file_location("audit_case", Path(__file__).with_name("channel_audit.py"))
ch = module_from_spec(spec)
spec.loader.exec_module(ch)


def packet():
    return dict(links=[["10K-1%", ".1uF-CER", [["GPIO1", "NET_22K"]]],
                       ["IC", "0402", [["CLK", "VDD"]]]],
                neighbors=[["C1", "0603", ["LINE4k7", "GND"]]],
                targets=[["R1", "0402", ["NET_22K", "SCL"]]])


def test_patterns_and_console():
    for name in ("10K-1%", ".1uF-CER", "NET_22K", "LINE4k7", "4.7µF", "22Ω", "100 nF"):
        assert ch.printable(name)
    for name in ("GPIO1", "VDD", "0402", "SCL", "3.3V"):
        assert not ch.MARK.search(name)
    for name in ("token_10K", "key_10K", "https://sample.1uF", "sk-1K", "ghp_1K", "private_2K"):
        assert not ch.printable(name)


def test_no_names_in_stats():
    scan = ch.Screening()
    for stage in ("board00", "board01"):
        scan.add("case", stage, packet())
    out = scan.stats()
    assert out["distinctNames"] == 4
    assert out["affectedCases"] == 1 and out["affectedRequests"] == 2
    assert out["fields"]["linkMark"] == dict(scanned=4, hits=2, unique=1, cases=1)
    assert "NET_22K" not in json.dumps(out)


def create_candidates(tmp, identical):
    for name in ("control", "candidate"):
        path = tmp / name
        path.mkdir()
        (path / "board.sch").write_bytes(b"same")
        (path / "board.brd").write_bytes(b"old" if identical or name == "control" else b"other")
    (tmp / "audit").write_bytes(b"review")
    if not identical:
        (tmp / "post").write_bytes(b"review")


@pytest.mark.parametrize("identical", [True, False])
def test_review_sharing(tmp_path, identical):
    create_candidates(tmp_path, identical)
    row = dict(previousCandidate=dict(ok=True, strict=False),
               candidate=dict(ok=identical, strict=False), shared=True)
    stats = ch.compare_views(tmp_path, row, lambda pair: (b"review", {}))
    assert stats["shared"] == 1
    assert stats["projectionOnly"] == stats["sharedGradeDifference"] == int(not identical)
    if not identical:
        with pytest.raises(ValueError, match="sharing mismatch"):
            ch.compare_views(tmp_path, row, lambda p: (b"review", p))
        row["shared"] = False
        assert ch.compare_views(tmp_path, row, lambda p: (b"review", p))["promptSameScreenDifferent"] == 1


def proposal(key, ok, support, site="uncertain", raw=False):
    result = dict(written=True, ok=ok, strict=False)
    return dict(id=key, group="main", truth=["value:R1"], rawAccepted=raw, candidate=result,
                previousCandidate=dict(written=False), shared=False, final=result, sweep=support,
                dissent=[] if raw else [dict(cleared=True, site=site)])


def test_counterfactuals():
    def sim(ref, limit=True):
        return dict(ref=ref, complete=True, violation=False, constrained=limit)
    rows = [proposal("A", True, []), proposal("B", False, [sim("R1", False)]),
            proposal("C", True, [sim("C1")]), proposal("D", True, [sim("R1")]),
            proposal("E", True, [], site="value:R1"), proposal("F", True, [], raw=True)]
    out = ch.group(rows, {x["id"]: {"R1", "R2"} for x in rows})
    assert out["support"]["overrides"]["cases"] == 5
    assert out["support"]["uncertain"]["cases"] == 4
    assert out["support"]["uncertain"]["noSimulation"] == 1
    assert out["support"]["uncertain"]["responseOnly"] == 1
    replay = out["counterfactual"]
    assert [replay[k]["writes"] for k in ch.MODES] == [6, 4, 3, 2]
    assert replay["requireAny"]["withheldCorrect"] == 1
    assert replay["requireAny"]["withheldBad"] == 1
    assert replay["requireAny"]["falseRejectPct"] == 20
    assert replay["requireAny"]["misrepairPct"] == 0


def test_post_grade_evidence(tmp_path):
    def write(rel, obj):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = json.dumps(obj).encode()
        path.write_bytes(data)
        return sha256(data).hexdigest()
    key = "a" * 24
    row = proposal(key, True, [])
    row.update(batches=[dict(stage="board00", targets=["R1"])], usage={"board00": {}})
    report = dict(seal=write("sealed.json", {}), rows=[row])
    write("results.json", report)
    write(f"revised/{key}/staged.json", dict(new=dict(touched=["R1"], operating=[])))
    digest = write(f"working/{key}/board00", dict(messages=[{}, dict(content=json.dumps(packet()))]))
    receipt = f"board00-receipts/{key}.json"
    write(receipt, dict(hash=digest))
    out, names = ch.audit(tmp_path, report, None)
    assert names == {"10K-1%", ".1uF-CER", "NET_22K", "LINE4k7"}
    assert out["main"]["counterfactual"]["requireAny"]["misrepairPct"] is None
    assert not any(name in json.dumps(out) for name in names)
    write(receipt, dict(hash="wrong"))
    with pytest.raises(ValueError, match="receipt digest"):
        ch.audit(tmp_path, report, None)
