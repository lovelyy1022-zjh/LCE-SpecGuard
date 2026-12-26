"""Frozen native challenges in new official sample copies. No same-part prerequisite."""
import argparse
from pathlib import Path
import re
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"operating09"/"native"))
from isolated import native, load, save, directory, checked, read_copy, need, sha
from dual_fixture import COMMON, INJECT, clone, editor

native.OUT=native.ROOT/"artifacts"/"roles-native"
# Remove the historical filter that preselected same-value template cases.
begin=INJECT.index("  if(s.pins.length!==2")
end=INJECT.index("  sources.push",begin)
OMIT=INJECT[:begin]+"""
  if(s.pins.length<2||s.pins.length!==b.padCount||s.footprint!==b.footprint)
    throw Error("unsupported topology");
"""+INJECT[end:]


def inject(name, index, refs):
    need(refs and len(set(refs))==len(refs)<=6 and
         all(re.fullmatch(r"[A-Za-z]+[1-9][0-9]*",r) for r in refs),"reference")
    job=directory(name)
    job.mkdir(parents=True)
    cli=native.LcedaCli(tmp=job/"cli")
    data,archive=native.source(cli,index)
    file=clone(job,data)
    print(name,"inject",len(refs),flush=True)
    with editor(cli,file) as call:
        outcome=call("remove_selected",OMIT,refs=refs)
    save(job/"injection.json",outcome)
    frozen=checked(file)
    confirm=clone(job,read_copy(job,frozen))
    print(name,"reopen",flush=True)
    with editor(cli,confirm) as call:
        confirmed=call("confirm_fault",COMMON+"return await state();")
    save(job/"confirmed.json",confirmed)
    need(native.source(cli,index)[1]==archive and checked(file)==frozen,"input drift")
    save(job/"fixture.json",dict(index=index,refs=refs,archive=archive,original=sha(data),
                                  confirmed=checked(confirm),input=frozen,sessionsClosed=True))
    save(job/"input.json",frozen)
    print(name,"confirmed",len(confirmed["pcb"]["components"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("job")
    p.add_argument("index",type=int)
    p.add_argument("refs",nargs="+")
    a=p.parse_args()
    inject(a.job,a.index,a.refs)
