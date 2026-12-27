"""Prepare disposable native fixtures. Only pinned public projects can be cloned."""
import argparse
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import urlopen

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[1]/"limits09"/"native"))
from limit_pin import PIN_COMMON
from limit_fixture import (fixture,native,save,load,need,sha,clone,directory,
                           editor,read_copy,checked)


class TrialCli(native.LcedaCli):
    """A stalled trial is discarded. Never attach to or interrupt other sessions."""
    def invoke(self,session,name,code,args=None,timeout_ms=120000):
        return super().invoke(session,name,code,args,min(timeout_ms,120000))


@contextmanager
def loop():
    previous=native.OUT
    native.OUT=native.ROOT/"artifacts"/"loop-native"
    try:
        yield
    finally:
        native.OUT=previous


def records():
    rows=json.loads((HERE/"sources.json").read_bytes())
    keys={r["folder"]:r for r in rows}
    need(len(keys)==len(rows),"duplicate handle")
    for key,r in keys.items():
        need(re.fullmatch(r"f\d+_\d+",key) and re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",
             r["repo"]) and re.fullmatch("[0-9a-f]{40}",r["pin"]),"bad public source")
        need(r["path"].endswith(".eprj2") and all(".." not in r[k].split("/") for k in
             ("path","license")),"bad project member")
    return keys


def source(key,fetch=False):
    row=records()[key]
    base=directory(key)
    for field,member,digest in [("license","LICENSE","licenseDigest"),
                                ("path","design.eprj2","sha256")]:
        file=native.isolate(base/member)
        if not file.exists() and fetch:
            base.mkdir(parents=True,exist_ok=True)
            url="https://raw.githubusercontent.com/{}/{}/{}".format(
                  row["repo"],row["pin"],quote(row[field]))
            with urlopen(url,timeout=60) as stream:
                data=stream.read(8_000_000)
            need(sha(data)==row[digest],"unverified download")
            with file.open("xb") as f:
                f.write(data)
        data=file.read_bytes()
        need(sha(data)==row[digest],"source modified")
    need(data.startswith(b"SQLite format 3\x00"),"unsupported archive")
    return data


# Read first schematic and board only. Require explicit identity evidence on every target.
COMMON=PIN_COMMON.replace("schemas.length!==1","!schemas.length").replace(
    "pcbs.length!==1","!pcbs.length")
READ=COMMON+"return await state();"
SELECT=COMMON+fixture.MODIFY+r"""
const original=await state();
const layout={sheets:schemas[0].page.length,schemas:schemas.length,boards:pcbs.length};
const live=await eda.pcb_PrimitiveComponent.getAll();
const candidates=[];
for(const b of original.pcb.components){
 const ref=b.designator;
 if(!ref||!b.pads||b.pads.length<2)continue;
 if(original.pcb.components.filter(x=>x.designator===ref).length!==1)continue;
 const attr=one(original.attrs,ref);
 const rows=original.sch.netlist.rows.filter(x=>x.designator===ref);
 if(!attr.uniqueId||rows.length<2||!rows.every(x=>x.uniqueId===attr.uniqueId))continue;
 if(one(live,ref).primitiveLock)continue;
 const pins=b.pads.filter(t=>t.net&&rows.filter(z=>String(t.padNumber)===String(z.pinNumber)
    &&z.net===t.net).length===1&&b.pads.filter(z=>z.padNumber===t.padNumber).length===1);
 if(pins.length<2)continue;
 const pad=pins.sort((a,b)=>String(a.padNumber).localeCompare(String(b.padNumber)))[0];
 candidates.push({ref,pin:String(pad.padNumber),old:pad.net,new:"",count:pins.length});
}
candidates.sort((a,b)=>b.count-a.count||a.ref.localeCompare(b.ref));
if(!candidates.length)return {layout,original,unsupported:"no corroborated pin"};
const first=candidates[0];
const second=candidates.find(c=>c.ref!==first.ref&&c.old!==first.old)||candidates[1];
const changes=[first];
if(second){
 const other=second.old===first.old ? original.pcb.netNames.find(x=>x&&x!==second.old):first.old;
 if(other&&A.mode!=="open")second.new=other;
 changes.push(second);
}
if(A.mode==="triple"){
 const extra=candidates.find(c=>c!==first&&c!==second);
 if(extra)changes.push(extra);
}
for(const mod of changes)await alter(null,mod);
const missing=await state();
return {layout,original,changes,missing};
"""


def inject(name,key,mode):
    job=directory(name)
    data=source(key)
    job.mkdir(parents=True)
    cli=TrialCli(tmp=job/"cli")
    path=clone(job,data)
    print(name,"inject",mode,flush=True)
    with editor(cli,path) as call:
        result=call("loop_inject",SELECT,mode=mode)
    save(job/"injection.json",result)
    mark=checked(path)
    print(name,result["layout"],result.get("unsupported","targets"),len(result.get("changes",[])),
          flush=True)
    if result.get("unsupported"):
        return
    path=clone(job,read_copy(job,mark))
    with editor(cli,path) as call:
        state=call("loop_confirm",READ)
    save(job/"confirmed.json",state)
    need(source(key)==data,"changed source")
    read_copy(job,mark)
    save(job/"fixture.json",dict(case=key,mode=mode,original=sha(data),input=mark,
                                 confirmed=checked(path),sessionsClosed=True))
    save(job/"input.json",mark)
    print(name,"confirmed",len(state["pcb"]["components"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("prefix")
    p.add_argument("key",choices=records())
    p.add_argument("--mode",choices=("mixed","triple","open"),default="mixed")
    p.add_argument("--fetch",action="store_true")
    args=p.parse_args()
    with loop():
        if args.fetch:
            source(args.key,True)
        else:
            inject(args.prefix+"_"+args.key,args.key,args.mode)
