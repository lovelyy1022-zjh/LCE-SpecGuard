"""Only actual reviews enter the false-rejection denominator."""
from pathlib import Path
import sys
import json
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import grade_receipts as grader


def test_one_line_receipt_compatibility():
    source=grader.HERE/"bench_score.py"
    content=source.read_text("utf8")
    assert grader.digest(source)==grader.PIN
    assert content.count(grader.BEFORE)==1
    new=content.replace(grader.BEFORE,grader.AFTER)
    assert sum(a!=b for a,b in zip(content.splitlines(),new.splitlines()))==1
    compile(new,"submitted_score.py","exec")


def test_blocked_proposal_not_sent(tmp_path):
    folder=tmp_path/"loops"/"sample"
    folder.mkdir(parents=True)
    sample={k:dict(plan=dict(proposal=True,barriers=["hold"] if k!="C" else [])) for k in "ABC"}
    sample["mapping"]={"C":"valid"}
    path=folder/"case.json"
    path.write_text(json.dumps(sample),"utf8")
    assert grader.count(tmp_path,False)==(1,{"A":1,"B":1,"C":0})
    sample["mapping"]["A"]="invalid"
    path.write_text(json.dumps(sample),"utf8")
    with pytest.raises(ValueError,match="review assignment"):
        grader.count(tmp_path,False)


def test_no_registration_after_seal(tmp_path,monkeypatch):
    monkeypatch.setattr(grader,"stamp",lambda root:dict(files={"bench_score.py":grader.PIN}))
    (tmp_path/"locked.json").write_text("{}","utf8")
    with pytest.raises(ValueError,match="before unsealing"):
        grader.rule(tmp_path,True)
