"""Open only named and digest-pinned examples. Use editor APIs for all design access."""
import argparse
import json
import re
from urllib.parse import quote
from urllib.request import urlopen

from limit_fixture import (HERE,limits,native,load,save,directory,checked,read_copy,
                           need,sha,clone,editor,COMMON,fixture)


def manifest():
    records=json.loads((HERE/"public_examples.json").read_bytes())
    rows={}
    for r in records:
        need(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+",r["repo"]) and
             re.fullmatch(r"[a-f0-9]{40}",r["pin"]),"bad repository reference")
        need(re.fullmatch(r"f\d+_\d+",r["folder"]) and r["folder"] not in rows,"bad handle")
        need(r["path"].endswith(".eprj2") and not any(".." in r[k].split("/") for k in
             ("path","license")),"bad member")
        rows[r["folder"]]=r
    return rows


def source(key,fetch=False):
    row=manifest()[key]
    src=directory(key)
    def read(field,filename,digest):
        file=native.isolate(src/filename)
        if not file.exists() and fetch:
            src.mkdir(parents=True,exist_ok=True)
            url="https://raw.githubusercontent.com/{}/{}/{}".format(
                row["repo"],row["pin"],quote(row[field]))
            with urlopen(url,timeout=60) as sock:
                raw=sock.read(8000000)
            need(sha(raw)==row[digest],"download digest")
            with file.open("xb") as fp:
                fp.write(raw)
        raw=file.read_bytes()
        need(sha(raw)==row[digest],"source digest")
        return raw
    read("license","LICENSE" if row["license"]=="LICENSE" else "hardware-notice","licenseDigest")
    data=read("path","design.eprj2","sha256")
    need(data.startswith(b"SQLite format 3\x00"),"not a native project")
    return data


# The single-board, single-page constraint in COMMON fails closed.
SELECT=r"""
const components=original.sch.components;
const population=[];
for (const s of components){
  const ref=s.designator;
  if(!ref||!s.pins||s.pins.length<2||components.filter(p=>p.designator===ref).length!==1)continue;
  const b=original.pcb.components.filter(p=>p.designator===ref);
  if(b.length!==1||b[0].padCount!==s.pins.length||b[0].footprint!==s.footprint)continue;
  const comp=one(await eda.pcb_PrimitiveComponent.getAll(),ref);
  if(comp.primitiveLock)continue;
  const attr=one(original.attrs,ref);
  const leads=original.sch.netlist.rows.filter(p=>p.designator===ref&&p.net);
  const ok=b[0].pads.filter(p=>p.net&&leads.some(
      x=>String(p.padNumber)===String(x.pinNumber)&&x.net===p.net));
  population.push({ref,s,b:b[0],dual:attr.uniqueId&&attr.uniqueId===s.uniqueId,
    both:!!s.value&&s.value===attr.value,ok});
}
const stable=population.filter(p=>p.dual&&p.s.pins.length===2&&/^[RC]\d+$/.test(p.ref)&&
                               p.ok.length===2).sort((x,y)=>x.ref.localeCompare(y.ref));
const matches=stable.filter(p=>p.both);
const valuePart=matches.find(p=>p.ref.startsWith("R"))||matches[0];
const free=stable.filter(p=>p!==valuePart);
const victim=free[Math.floor(free.length/2)]||stable[0]||population.find(p=>p.ok.length);
if(!victim)throw Error("no linked removable component");
const swap=free.find(p=>p!==victim);
const refs=A.scope==="pin" || A.scope==="pair"?[]:[victim.ref];
A.wrong=null;
if(A.scope==="pin"){
 const endpoint=stable[0]||victim;
 A.open=endpoint.ref;
 A.pin=String(endpoint.ok[0].padNumber);
}else if(A.scope!=="missing" && swap && valuePart && victim!==valuePart){
 A.wrong=valuePart.ref;
 A.value=valuePart.ref.startsWith("R")?"938k ±1%":"2.7nF/50V";
 A.open=swap.ref;
 A.pin=String(swap.ok[0].padNumber);
}
if(!refs.length&&!A.open)throw Error("no eligible pin");
"""

PUBLIC_JS=fixture.INJECT.replace("const refs=A.refs;",SELECT).replace(
    "return {original,missing,fills,cutFills,wrong,open};",
    "return {original,missing,fills,cutFills,wrong,open,refs};").replace(
    "const cutFills=await fill();",r"""
if(A.scope==="pin"){
  const rows=original.sch.netlist.rows.filter(x=>x.designator===A.open&&String(x.pinNumber)===A.pin);
  if(rows.length!==1||!rows[0].net)throw Error("pin missing");
  open={ref:A.open,pin:A.pin,old:rows[0].net,new:""};
  await alter(null,open);
}
const cutFills=await fill();""")
need(SELECT in PUBLIC_JS,"wrong injection template")

SCOPES={"f5_1":"triple","f13_0":"pair","f6_0":"pin","f3_0":"missing",
        "f0_0":"pin","f10_3":"pair","f11_0":"pin"}


def inject(name,key):
    data=source(key)
    job=directory(name)
    job.mkdir(parents=True)
    cli=native.LcedaCli(tmp=job/"cli")
    file=clone(job,data)
    print(name,"begin",flush=True)
    with editor(cli,file) as call:
        result=call("inject_public",PUBLIC_JS,scope=SCOPES[key])
    save(job/"injection.json",result)
    mark=checked(file)
    clone2=clone(job,read_copy(job,mark))
    print(name,"confirm",flush=True)
    with editor(cli,clone2) as call:
        current=call("confirm_public",COMMON+"return await state();")
    save(job/"confirmed.json",current)
    need(source(key)==data and checked(file)==mark,"source drift")
    save(job/"fixture.json",dict(case=key,original=sha(data),input=mark,
                                  confirmed=checked(clone2),sessionsClosed=True))
    save(job/"input.json",mark)
    print(name,"confirmed",len(current["pcb"]["components"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("prefix")
    p.add_argument("keys",nargs="+",choices=manifest())
    p.add_argument("--fetch",action="store_true")
    args=p.parse_args()
    with limits():
        for key in args.keys:
            if args.fetch:
                source(key,True)
            else:
                inject(args.prefix+"_"+key,key)
