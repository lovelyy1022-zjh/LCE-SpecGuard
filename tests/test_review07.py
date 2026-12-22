from pathlib import Path
import json
from unittest.mock import MagicMock
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
sys.path.insert(0, str(ROOT.parent/"scripts"))
from lce_specguard import review07 as app
from test_audit_r5_regressions import IDENT, good_tx
import copy07


class Double:
    def __init__(self, mode):
        self.mode = mode
        self.calls = [{}]

    def ask(self, prompt, card, fmt, label):
        self.calls.append({"label": label})
        if self.mode == "timeout":
            raise TimeoutError()
        if self.mode in ("garbage", "{}", "null", "[]", "refuse"):
            return self.mode
        if label == "feedback":
            return '{"decision":"finish","summary":"done"}'
        if label.endswith("_params"):
            data = {"to": "IC_rails", "value": "4700"}
            if self.mode == "voltage":
                data.update(to="ground")
            if self.mode == "extra":
                data.update(command="pcb")
            if self.mode == "value":
                data.update(value="5100")
            return json.dumps(data)
        if self.mode == "early" and card["net"] == "VBUS":
            return '{"finalize":[]}'
        ans = {k: v.get("enum", [""])[0] for k, v in fmt["properties"].items()}
        ans["verdict"] = app.UNKNOWN
        if "count" in ans:
            ans["count"] = card["count"]
            if self.mode != "empty" and (not card["resistors"] or self.mode == "existing"):
                ans.update(at="U2.42" if card["net"].endswith("SCL") else "U2.43",
                           verdict="missing_pullup:add_pullup")
                if self.mode == "wrong":
                    ans.update(at="U2.43")
                if self.mode == "fabricated":
                    ans.update(at="Z9.42")
                if self.mode == "duplicate":
                    return json.dumps(ans)[:-1] + ', "verdict":"NA"}'
        return json.dumps(ans)


def simulate(tmp_path, mode):
    data = json.loads((ROOT/"frozen/case2_injected/input.json").read_text(encoding="utf8"))
    data["meta"] = IDENT
    tk = MagicMock()
    tk.session_id.return_value = "mine"
    tk.current_project_uuid.return_value = IDENT["projectId"]
    tk.extract_electrical_context.side_effect = [data, {} if mode == "stale" else data]
    tx = good_tx()
    if mode == "rollback":
        tx["rollback"]["consistent"] = False
    tk.apply_schematic_patch.return_value = tx
    conflict = mode == "conflict"
    src = app.LiveSource(tk, allow_write=mode != "readonly", rollback_after_verify=mode != "commit",
                         expected_identity=IDENT, session_audit=lambda: dict(
                             ok=True, active=[{"sessionId":"mine"}], foreign=[{"sessionId":"other"}] if conflict else []))
    return app.review(src, Double(mode), tmp_path), tk.apply_schematic_patch


@pytest.mark.parametrize("mode", ["empty", "refuse", "{}", "[]", "null", "garbage", "timeout",
                                  "wrong", "fabricated", "early", "duplicate", "extra", "value",
                                  "voltage", "existing", "stale", "conflict", "readonly", "commit"])
def test_fail_closed(tmp_path, mode):
    result, write = simulate(tmp_path, mode)
    write.assert_not_called()
    if mode in ("refuse", "{}", "[]", "null", "garbage", "empty", "timeout"):
        assert not result["findings"] and not result["proposals"]
    if mode in ("early", "duplicate", "wrong", "timeout", "garbage"):
        assert not result["finalized"]


@pytest.mark.parametrize("mode", ["valid", "rollback"])
def test_once(tmp_path, mode):
    result, write = simulate(tmp_path, mode)
    write.assert_called_once()
    assert write.call_args.kwargs["rollback_after_verify"] is True
    assert result["execution"]["ok"] == (mode == "valid")
    assert result["execution"]["stopWriting"] == (mode == "rollback")
    assert result["followup"]["decision"] == "finish"


def test_snapshot_cannot_execute(tmp_path):
    data = json.loads((ROOT/"frozen/case2_injected/input.json").read_text(encoding="utf8"))
    src = app.SnapshotSource(data)
    src.allow_write = True
    src.execute_plan = MagicMock()
    report = app.review(src, Double("valid"), tmp_path)
    assert report["eligible"] and not report["writable"]
    src.execute_plan.assert_not_called()


def test_exclusions(tmp_path, monkeypatch):
    monkeypatch.setattr(copy07, "ROOT", tmp_path)
    reg = Path(copy07._registry_status()["path"])
    (tmp_path/"baseline_06.json").write_text(json.dumps(
        {"files":{"tests/cases/projects_registry.json":copy07.sha(reg)}}),encoding="utf8")
    blocked = next(iter(copy07._registry_status()["cases"].values()))["projectUuid"]
    with pytest.raises(RuntimeError):
        copy07.exclusions(blocked, tmp_path)
    (tmp_path/"interrupted").mkdir()
    with pytest.raises(FileNotFoundError):
        copy07.exclusions("new", tmp_path)


@pytest.mark.parametrize("status", [{"ok":False}, {"ok":True, "value":None}, {"ok":True, "value":[{}]}])
def test_inventory(status):
    cli = MagicMock()
    cli.run.return_value = status
    with pytest.raises(RuntimeError):
        copy07.StrictCli.list_sessions(cli)


@pytest.mark.parametrize("rails", [{}, {"X": []}, {"X": ["A","B"]}, {"X":["A"], "Y":["B"]}])
def test_ambiguous_rail(rails):
    with pytest.raises(ValueError):
        app.resolve_role({"IC_rails": rails}, "IC_rails")


def test_rename_and_unequal_domain():
    assert app.resolve_role({"IC_rails": {"A":["5V"],"B":["5V"]}}, "IC_rails") == "5V"
    assert app.normalize("add_decoupling", "100") == "100nF"


def test_duplicate_output_field():
    with pytest.raises(ValueError):
        app.decode('{"to":"ground","to":"IC_rails","value":"4700"}', app.params({}))
