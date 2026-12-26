import json

import pytest
from lce_specguard.branch_gate import main, review, reconcile


def make(n):
    expected = {f"R{i}": dict(kind="series", nodes=[f"V{i}", "GND"], supply="4 V",
                             unit="mA", range=["1.5", "2.5"]) for i in range(n)}
    observed = [dict(id=k, connections={"R": v["nodes"]}, resistance="2 kΩ")
                for k, v in expected.items()]
    return expected, observed


def test_all_independent_branches_checked():
    spec, obs = make(13)
    assert review(spec, obs, "残留")["pass"] is True
    for i in (0, 5, 12):
        obs[i]["resistance"] = "1 kΩ"
    check = review(spec, list(reversed(obs)), "通过")
    assert check["decision"] == "corrected" and check["answer"] == "残留"
    assert len(check["checks"]) == 13 and check["pass"] is False
    assert set(check["failed"]) == {"R0", "R5", "R12"}
    check = review(spec, obs[:-1], "通过")
    assert check["decision"] == "manual" and check["answer"] is None
    assert set(check["failed"]) == {"R0", "R5"} and check["uncertain"] == ["R12"]
    assert not check["pass"]


def test_never_approve_incomplete_evidence():
    assert reconcile("通过", dict(status="resolved", answer="通过", checks=[]))["answer"] is None
    assert review({}, [], "通过")["decision"] == "manual"
    spec, obs = make(3)
    with pytest.raises(ValueError):
        review(spec, obs, "unexpected")
    good = review(spec, obs)
    assert good["answer"] == "通过" and good["decision"] == "computed"
    assert review(spec, obs, "通过")["decision"] == "confirmed"


def test_cli_read_only(tmp_path, capsys):
    a, b = tmp_path/"contract.json", tmp_path/"observations.json"
    spec, obs = make(5)
    a.write_text(json.dumps(spec), encoding="utf8")
    args = [str(a), str(b), "--proposal", "通过"]
    for status in (0, 1, 2):
        if status == 1:
            obs[3]["resistance"] = "4 kΩ"
        if status == 2:
            obs.append(obs[0])
        b.write_text(json.dumps(obs), encoding="utf8")
        original = (a.read_bytes(), b.read_bytes())
        assert main(args) == status
        assert json.loads(capsys.readouterr().out)["pass"] == (status == 0)
        assert original == (a.read_bytes(), b.read_bytes())
    a.write_text('{"A": {}, "A": {}}', encoding="utf8")
    with pytest.raises(SystemExit) as failure:
        main(args)
    assert failure.value.code == 2
