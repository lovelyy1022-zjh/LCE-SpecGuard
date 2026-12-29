from pathlib import Path
import sys
import pytest

sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_copy as app


def test_fresh_folder_or_abort(tmp_path):
    src=tmp_path/"original"
    src.mkdir()
    for dest in [src,tmp_path,src/"nested"]:
        with pytest.raises(ValueError,match="fresh separate"):
            app.inspect(src,dest)
    assert not list(src.iterdir())


def test_skip_cloud_unless_explicit(tmp_path,monkeypatch):
    src=tmp_path/"original"
    src.mkdir()
    monkeypatch.setattr(app,"pair",lambda p:{})
    monkeypatch.setattr(app,"packets",lambda d:{})
    monkeypatch.setattr(app,"origin",lambda d,r:{})
    monkeypatch.setattr(app.scan,"census",lambda d,r:{})
    monkeypatch.setattr(app,"vote",lambda *a:pytest.fail("unexpected dispatch"))
    plan=dict(claims=[],edits=[],barriers=[],preview=False)
    case=dict(C=dict(plan=plan,suggestions=[],local=[]),mapping={"C":"held"},estimates={},orders={},entry={})
    monkeypatch.setattr(app,"prepare_case",lambda *a:case)
    summary=app.inspect(src,tmp_path/"output")
    assert summary["model"] is None and summary["disposition"]=="manual"


def test_unexpected_mode_blocks_dispatch(tmp_path):
    with pytest.raises(ValueError,match="unsupported reviewer"):
        app.inspect(tmp_path,tmp_path.parent/"other",mode="automatic")
