from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parent))
import audit_nominal as app
import recount_nominal as counts


def test_daily_output_separate_and_explicit(tmp_path):
    src=tmp_path/"source"
    src.mkdir()
    for output in [tmp_path,src,src/"nested"]:
        with pytest.raises(ValueError,match="separate destination"):
            app.inspect(src,output)
    with pytest.raises(ValueError,match="provide both"):
        app.inspect(src,tmp_path/"manual",procurement=tmp_path)
    with pytest.raises(ValueError,match="invalid mode"):
        app.inspect(src,tmp_path/"manual",mode="unsafe")
    assert not list(src.iterdir())


def test_code_reversal_recovers_parts():
    one=dict(input=1,output=1,labels={"R1":"open","C3":"clear"})
    two=dict(input=1,output=1,labels={"C3":"common","R1":"open"})
    v=dict(first=one,second=two,count=2,changes=["C3"])
    out=counts.agreement({"same":v})
    assert out["boards"]==0 and out["stable"]==1 and out["comparable"]==2
    v["changes"]=[]
    with pytest.raises(ValueError,match="order record"):
        counts.agreement({"same":v})


def test_invalid_is_not_consensus():
    entry=dict(input=5,output=12,labels=None)
    v=dict(first=entry,second=entry,count=3,changes=None)
    stats=counts.agreement({"key":v})
    assert stats["components"]==3
    assert not stats["comparable"] and not stats["boards"]
