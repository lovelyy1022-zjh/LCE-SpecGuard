"""Conservative public sensor: the pin must be explicitly connected on both documents.
On multi-page projects this profile reads the first schematic page and the netlist,
writes only one PCB pin, and never calls schematic mutation methods.
"""
import argparse
from limit_fixture import (native,limits,COMMON,fixture,directory,need,save,sha,
                           editor,clone,read_copy,checked)
from limit_public import source,manifest

PIN_COMMON=COMMON.replace('schemas[0].page?.length!==1','!schemas[0].page?.length')
PIN_SELECT=PIN_COMMON + fixture.MODIFY + r"""
const original=await state();
const layout={sheets:schemas[0].page.length,pcb:pcbs.length};
const candidates=[];
const live=await eda.pcb_PrimitiveComponent.getAll();
for(const comp of original.pcb.components){
 const ref=comp.designator;
 if(!ref||!comp.pads||comp.pads.length!==2||!/^[RC]\d+$/.test(ref))continue;
 if(original.pcb.components.filter(x=>x.designator===ref).length!==1)continue;
 const item=one(live,ref);
 if(item.primitiveLock)continue;
 const rows=original.sch.netlist.rows.filter(x=>x.designator===ref);
 const symbol=original.sch.components.filter(x=>x.designator===ref);
 const attr=one(original.attrs,ref);
 if(!attr.uniqueId||!rows.length||!rows.every(x=>x.uniqueId===attr.uniqueId))continue;
 for(const pad of comp.pads){
   const pin=String(pad.padNumber);
   const match=rows.filter(x=>String(x.pinNumber)===pin);
   if(match.length===1 && pad.net && match[0].net===pad.net){
     candidates.push({ref,pin,old:pad.net,new:"",page:symbol.length===1});
   }
 }
}
if(!candidates.length)return {layout,original,unsupported:true};
candidates.sort((a,b)=>Number(b.page)-Number(a.page)||a.ref.localeCompare(b.ref)||a.pin.localeCompare(b.pin));
const open=candidates[0];
await alter(null,open);
const missing=await state();
return {layout,original,missing,open,wrong:null,refs:[]};
"""


def inject(name,key):
    data=source(key)
    job=directory(name)
    job.mkdir(parents=True)
    path=clone(job,data)
    cli=native.LcedaCli(tmp=job/"cli")
    print(name,"start",flush=True)
    with editor(cli,path) as call:
        result=call("single_pin",PIN_SELECT)
    save(job/"injection.json",result)
    mark=checked(path)
    if result.get("unsupported"):
        print(name,"no explicit linked pin",result["layout"],flush=True)
        return
    path=clone(job,read_copy(job,mark))
    print(name,"confirm",result["layout"],flush=True)
    with editor(cli,path) as call:
        current=call("pin_readback",PIN_COMMON+"return await state();")
    save(job/"confirmed.json",current)
    need(source(key)==data,"input changed")
    read_copy(job,mark)
    save(job/"fixture.json",dict(case=key,original=sha(data),input=mark,
                                 confirmed=checked(path),sessionsClosed=True,pinOnly=True))
    save(job/"input.json",mark)
    print(name,"confirmed",len(current["pcb"]["components"]),flush=True)


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("prefix")
    p.add_argument("key",choices=manifest())
    args=p.parse_args()
    with limits():
        inject(args.prefix+"_"+args.key,args.key)
