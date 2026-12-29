"""Serial native replay on checked copies. Original files and previous proofs stay immutable."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import subprocess
import sys

HERE=Path(__file__).resolve().parent
BASE=HERE.parents[1]/"independent09"/"native"
sys.path.insert(0,str(BASE))
import native_batch as old
from native_batch import (ready,manifest,need,native,atomic,editor,clone,directory,
                          native_record,load,sha,pair_samples)
from pair_base import READ,read_copy
from arb_journal import seal
from pair_run import WRITE
import native_bom_trial as bom

OUT=native.ROOT/"artifacts"/"arbscan09"/"native"
CASES={"pins4":"fresh4","values":"fresh4","pins1":"fresh1","pins3":"fresh3"}


@contextmanager
def prior():
    saved=native.OUT
    native.OUT=old.OUT
    try:
        yield
    finally:
        native.OUT=saved


def source(case):
    with prior():
        return old.upstream(CASES[case])


def supply():
    with prior():
        return bom.vendor()


def request(case):
    if case=="values":
        return bom.BATCH,dict(mod=bom.INJECT)
    key=CASES[case]
    with prior(),old.fixture(key):
        return pair_samples.INJECT,dict(ops=pair_samples.defects(key))


def bridge(call,label,body,**kwargs):
    # Avoid splitting a multi-byte character when the CLI streams large replies.
    # Any replacement codepoint originating inside the editor remains detectable.
    script="const snapshot=await(async()=>{"+body+r"""
})();
const payload=JSON.stringify(snapshot).replace(/[^\x20-\x7e]/g,
    c=>"\\u"+c.charCodeAt(0).toString(16).padStart(4,"0"));
return {payload,size:payload.length};
"""
    answer=call(label,script,**kwargs)
    text=answer["payload"]
    need(text.isascii() and len(text)==answer["size"],"truncated bridge response")
    state=json.loads(text)
    need("\ufffd" not in json.dumps(state,ensure_ascii=False),"ambiguous text")
    return state


def trial_root():
    need(OUT==OUT.resolve(),"redirected work area")
    native.OUT=OUT


def inject(case):
    job=directory(case)
    data=source(case)
    code,kwargs=request(case)
    job.mkdir()
    atomic(job,"lock",dict(source=sha(data),script=seal(code),mutation=seal(kwargs),
                           transport=sha(Path(__file__).read_bytes().replace(b"\r\n",b"\n"))))
    path=clone(job,data)
    cli=native.LcedaCli(tmp=job/"cli")
    print(case,"inject",flush=True)
    with editor(cli,path) as call:
        trace=bridge(call,"apply_fixture",code,**kwargs)
    atomic(job,"injection",trace)
    atomic(job,"input",native_record(path))
    need(source(case)==data,"source drift")


if __name__=="__main__":
    trial_root()
    cli=ready()
    for name in sys.argv[1:]:
        need(name in CASES,"unknown replay")
        inject(name)
    native.sessions(cli)
