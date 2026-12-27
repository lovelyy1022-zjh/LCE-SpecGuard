import json
from pathlib import Path
import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_device_panel import marked_board, open_pair
from view_check import inspect, gate, pair


def test_preview_and_candidate_are_separate(tmp_path):
    source, out = tmp_path/"source", tmp_path/"trial"
    original = marked_board()
    gate.snapshot(source, original)
    result = inspect(source, preview=out)
    assert result["approval"] == "manual" and result["nominalConflicts"] == ["common:R3"]
    assert result["steps"][0]["accepted"] and not result["after"]["nominalConflicts"]
    assert pair(source) == original
    json.dumps(result, allow_nan=False)
    if result["previewWritten"]:
        reviewed = inspect(source, out, ["common:R3"])
        assert reviewed["individual"][0]["ok"]
        with pytest.raises(ValueError):
            inspect(source, preview=out)
    else:
        assert not out.exists() and result["after"]["counterfactual"]["veto"]


def test_checked_contact_and_failed_declarations(tmp_path):
    a, b = tmp_path/"before", tmp_path/"after"
    x, y = open_pair()
    gate.snapshot(a, x)
    gate.snapshot(b, y)
    row = inspect(a, b, ["open:R3.1"], tmp_path/"no_change")
    assert row["individual"][0]["ok"] and not row["previewWritten"]
    assert not (tmp_path/"no_change").exists()
    for ops in ([], ["open:R3.2"], ["open:R3.1"]*2):
        with pytest.raises(ValueError):
            inspect(a, b, ops)
    assert pair(a) == x and pair(b) == y
