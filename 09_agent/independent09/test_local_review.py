"""The local reviewer must not be credited as a paid response or see a proposal."""
import json
from pathlib import Path
import sys

import pytest
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
import publish_local_review as local
from trial_inputs import obj


def reply(value):
    return dict(done=True,model=local.MODEL,prompt_eval_count=500,eval_count=23,
                done_reason="stop",message=dict(content=value))


def test_packet_identity():
    system=dict(role="system",content=local.chain.AUDIT)
    messages=[system,dict(role="user",content="test pair")]
    src=json.loads(local.flow.sol.body(dict(messages=messages,format=local.chain.FORMAT)))
    result=local.payload(json.dumps(src))
    assert result["messages"]==messages and result["format"]==local.chain.FORMAT
    assert not result["think"] and result["model"]=="qwen3:4b"
    src["messages"][0]["content"]="arbitrary override"
    with pytest.raises(ValueError):
        local.payload(json.dumps(src))


@pytest.mark.parametrize("value",[
    '{"alerts":[]}', '{"uncertain":1,"alerts":[]}', '{"uncertain":false,"alerts":[null]}',
    '{"uncertain":true,"alerts":[{"kind":"unknown","ref":"C1","pad":""}]}',
    '{"uncertain":false,"alerts":[{"kind":"open","ref":"U1","pad":"1"}]}',
    '{"uncertain":false,"alerts":[],"alerts":[]}', 'not JSON',
])
def test_invalid_response(value):
    assert local.validated(reply(value)) is None


def test_accept_only_complete():
    good=reply('{"alerts":[],"uncertain":false}')
    assert local.validated(good)==dict(uncertain=False,alerts=[])
    assert local.validated(dict(good,done_reason="length")) is None
    for patch in (dict(done=False),dict(model="wrong"),dict(prompt_eval_count=8192)):
        with pytest.raises(ValueError):
            local.validated(dict(good,**patch))


def test_offline_inventory():
    import recount_trial
    import copy
    from hashlib import sha256
    data=obj(HERE/"report.json")
    record=data["localReview"]
    assert record["reviewCode"]==sha256(Path(local.__file__).read_bytes().replace(b"\r\n",b"\n")).hexdigest()
    assert record["unique"]==len(record["receipts"])==36 and record["logical"]==66
    assert record["digest"]==local.DIGEST and data["fees"]["calls"]==87
    assert record["abortedPaidAttempts"]==record["unique"]
    recount_trial.audit_local(data)
    bad=copy.deepcopy(data)
    bad["localReview"]["receipts"].popitem()
    with pytest.raises(ValueError):
        recount_trial.audit_local(bad)
    del bad["localReview"]
    with pytest.raises(ValueError):
        recount_trial.audit_local(bad)
