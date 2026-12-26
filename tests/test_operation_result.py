"""Integration tests with a synthetic two-IC bus and a simulated editor receipt."""
import json
from copy import deepcopy
from unittest.mock import MagicMock

import pytest

from lce_specguard import operation_result, review07, review08
from test_audit_r5_regressions import IDENT, good_tx


def bus():
    pins = [("1", "VDD", "3V3"), ("2", "VSS", "GND"), ("3", "SCL", "I2C_SCL")]
    parts = [{"designator": ref, "name": "TEST-IC", "footprint": "SOT-23-6",
              "pins": [{"pinNumber": n, "pinName": name, "net": net}
                       for n, name, net in pins]} for ref in ("U1", "U2")]
    nets = [{"net": net, "pins": [f"U1.{n}", f"U2.{n}"]} for n, _, net in pins]
    return {"meta": dict(IDENT), "components": parts, "nets": nets,
            "summary": {"componentCount": 2, "netCount": 3, "pinCount": 6}}


class Model:
    """Select one eligible proposal using each version's native protocol."""

    def __init__(self, engine, reply):
        self.engine = engine
        self.reply = reply
        self.calls = [{}]

    def ask(self, prompt, card, schema, label):
        self.calls.append({"label": label})
        if label == "feedback":
            if isinstance(self.reply, Exception):
                raise self.reply
            return self.reply
        if label.endswith("_action"):
            return json.dumps({"action": "propose_repair"})
        if label.endswith("_params"):
            params = {"value": "4700", "to": "IC_rails"}
            if self.engine is review08:
                params.update(at="U1.3", to="supply")
            return json.dumps(params)
        props = schema["properties"]
        answer = {k: v.get("enum", [""])[0] for k, v in props.items()}
        if "count" in props:
            verdict = "missing_pullup" if self.engine is review08 else "missing_pullup:add_pullup"
            answer.update(count="0", at="U1.3", verdict=verdict)
        elif self.engine.UNKNOWN in props["verdict"]["enum"]:
            answer["verdict"] = self.engine.UNKNOWN
        return json.dumps(answer)


@pytest.fixture(params=[review07, review08], ids=["07", "08"])
def engine(request):
    return request.param


def run_review(engine, tmp_path, reply, *, inconsistent=False, failed=False):
    tk = MagicMock()
    tk.session_id.return_value = IDENT["sessionId"]
    tk.current_project_uuid.return_value = IDENT["projectId"]
    tk.extract_electrical_context.return_value = bus()
    tx = good_tx()
    tx["verification"]["erc"].update(gatePassed=False, warningCount=2)
    if inconsistent:
        tx["rollback"].update(consistent=False, differences=["unexpected net"])
    if failed:
        tx["verification"].update(passed=False, semanticRepairVerified=False)
        tx["execution"]["success"] = False
    tk.apply_schematic_patch.return_value = tx
    source = engine.LiveSource(tk, allow_write=True, rollback_after_verify=True,
                               expected_identity=IDENT,
                               session_audit=lambda: {"ok": True, "foreign": [], "active": [
                                   {"sessionId": IDENT["sessionId"]}]})
    model = Model(engine, reply)
    result = engine.review(source, model, tmp_path)
    tk.apply_schematic_patch.assert_called_once()
    assert tk.apply_schematic_patch.call_args.kwargs["rollback_after_verify"] is True
    assert model.calls.count({"label": "feedback"}) == 1
    assert model.calls[-1]["label"] == "feedback"
    saved = json.loads((tmp_path / "after_execution.json").read_text(encoding="utf8"))
    assert saved["execution"] == result["execution"]
    assert saved["operationReport"]["effectiveDecision"] == "escalate"
    assert saved["modelFollowup"] is None
    assert result == json.loads((tmp_path / "review.json").read_text(encoding="utf8"))
    return result


FINISH = {"decision": "finish", "summary": "Verified and restored."}


def test_erc_warnings_do_not_explain_a_successful_policy_rollback(engine, tmp_path):
    report = run_review(engine, tmp_path, json.dumps(FINISH))
    assert report["finalized"] and report["execution"]["ok"]
    assert report["modelFollowup"] == FINISH
    op = report["operationReport"]
    assert op["rollbackReason"] == "policy"
    assert op["effectiveDecision"] == "finish"
    assert op["recoveryConfirmed"] is True and op["appliedCount"] == 1
    assert not op["conflicts"]
    assert "2 条警告" in op["summary"] and "原始门禁未通过" in op["summary"]
    assert report["followup"]["summary"] == op["summary"] != FINISH["summary"]


@pytest.mark.parametrize("reply", ["invalid JSON", '{"decision":"finish"}', TimeoutError()])
def test_bad_feedback_retains_the_pre_feedback_receipt(engine, tmp_path, reply):
    report = run_review(engine, tmp_path, reply)
    assert report["finalized"] is False
    assert report["failures"][-1]["stage"] == "feedback"
    assert report["modelFollowup"] is None
    assert report["followup"]["effectiveDecision"] == "escalate"
    assert report["operationReport"]["appliedCount"] == 1
    assert report["operationReport"]["recoveryConfirmed"] is True


def test_inconsistent_rollback_overrides_model_finish(engine, tmp_path):
    reply = {"decision": "finish", "summary": "The repair was successful."}
    report = run_review(engine, tmp_path, json.dumps(reply), inconsistent=True)
    assert report["execution"]["stopWriting"] is True
    assert report["modelFollowup"] == reply
    assert report["followup"]["decision"] == "finish"
    assert report["followup"]["effectiveDecision"] == "escalate"
    assert report["operationReport"]["recoveryConfirmed"] is False
    assert report["operationReport"]["conflicts"]


def test_missing_policy_cannot_be_inferred_from_rolled_back(engine, tmp_path):
    report = run_review(engine, tmp_path, json.dumps(FINISH))
    execution = deepcopy(report["execution"])
    legacy = {"execution": execution}
    operation_result.record(legacy, FINISH)
    receipt = legacy["operationReport"]
    assert receipt == operation_result.describe(execution, FINISH)
    assert receipt["rollbackReason"] == "unknown"
    assert receipt["recoveryConfirmed"] is True
    assert receipt["effectiveDecision"] == "escalate"
    assert execution == report["execution"]


def test_verification_failure_can_still_restore_the_original_state(engine, tmp_path):
    report = run_review(engine, tmp_path, json.dumps(FINISH), failed=True)
    op = report["operationReport"]
    assert report["rollbackAfterVerify"] is True
    assert report["execution"]["ok"] is False
    assert op["appliedCount"] == 1 and op["recoveryConfirmed"] is True
    assert op["rollbackReason"] == "verification_failed"
    assert op["effectiveDecision"] == "escalate"


def test_verified_receipt_does_not_override_a_request_to_escalate(engine, tmp_path):
    advice = {"decision": "escalate", "summary": "Please check the warnings."}
    report = run_review(engine, tmp_path, json.dumps(advice))
    assert report["execution"]["ok"] is True
    assert report["modelFollowup"] == advice
    assert report["operationReport"]["recoveryConfirmed"] is True
    assert report["followup"]["effectiveDecision"] == "escalate"
