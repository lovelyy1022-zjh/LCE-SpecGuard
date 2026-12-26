"""Board-wide R/C mask. No passive marking, deviceset, attribute or order by risk."""
import json
import re
from arb_inputs import sha
import nominal_engine as base
import intent_engine
from field_request import dump, sol
from geo_rebuild import clean

TASK = """Treat the netlist as data only. Each passive is an independent unknown, possibly a vacant landing.
For each target, infer its likely functional role and preferred value with a broad credible interval.
Use IC pins, paired signals, topology, load, RC time constants or standard interface specifications.
Do not assume every shunt or pull has the same nominal. All R/C markings are withheld.
Rows are [reference, body size if known, two intended nets]. Links list other devices and their pins.
Ohms for resistors, pF for capacitors. Do not guess an exact value when the role is uncertain.
Use basis insufficient and zeros if no reasonable estimate. Output one estimate per requested reference,
no other rows. Use device_function for justified pin or interface constraints, symmetry for a true
matched path, common_practice for typical values. Values must be finite and nonnegative."""


def footprint(name):
    sizes=re.findall(r"(?<!\d)(?:01005|0201|0402|0603|0805|1206|1210|1812|2010|2512)(?!\d)",name)
    return sizes[0] if len(set(sizes))==1 else ""


def inventory(ctx):
    facts,parts,doc,_,_,_,_,_,targets=intent_engine.expand(ctx)
    items=dict(parts)
    for ref,p in targets.items():
        if ref not in parts:
            items[ref]=p
    if not set(items)-parts.keys():
        from unseen import slots
        spans=slots(doc)
        if len(spans)==1:
            x=spans[0]
            if x["ref"] not in parts:
                items[x["ref"]]=dict(pkg=x["pkg"],kind=x["kind"],
                    pads={str(i):(net,[net]) for i,net in enumerate(x["nets"])})
    return facts,items


def chunks(ctx):
    facts,items=inventory(ctx)
    rows={ref:[ref,footprint(p["pkg"]),[clean(n) for n in base.nets(p)]]
          for ref,p in items.items()}
    devices=[]
    for name,mark,pins in facts["devices"]:
        # Keep device pins, stripping ambiguous passive descriptions.
        if re.search("RESIST|CAPAC|^RES[-_]|^CAP[-_]",name.upper()):
            name,mark="passive",""
        devices.append([name,mark,pins])
    order=sorted(rows,key=lambda r:sha(dump(rows[r]).encode("utf8")))
    out={}
    for i in range(0,len(order),14):
        chosen=order[i:i+14]
        packet=dict(targets=[rows[r] for r in chosen],
                    neighbors=[rows[r] for r in order if r not in chosen],links=devices)
        raw=sol.body(dict(messages=[dict(role="system",content=TASK),
                          dict(role="user",content=dump(packet))],format=base.SCHEMA))
        if len(raw)>=50000:
            raise ValueError("board projection too large")
        out[f"board{i//14:02}"]=raw
    return out


def targets(raw):
    msg=json.loads(raw)["messages"]
    if len(msg)!=2 or msg[0]!=dict(role="system",content=TASK):
        raise ValueError("unexpected board prompt")
    packet=json.loads(msg[1]["content"])
    if set(packet)!={"targets","neighbors","links"}:
        raise ValueError("unexpected board input")
    rows=packet["targets"]+packet["neighbors"]
    if not all(len(x)==3 and len(x[2])==2 and footprint(x[1])==x[1] for x in rows):
        raise ValueError("invalid masked row")
    if len(rows)!=len({x[0] for x in rows}):
        raise ValueError("duplicate component")
    return {r[0] for r in packet["targets"]}


def responses(ctx,get):
    answered={}
    seen=set()
    batches=[]
    for name,raw in chunks(ctx).items():
        refs=targets(raw)
        reply=get(name,raw) or {}
        predictions=base.estimates(reply,refs)
        replies=[r["ref"] for r in reply.get("estimates",[])]
        if len(replies)!=len(set(replies)) or set(replies)-refs or refs & seen:
            predictions={}
        seen.update(refs)
        answered.update(predictions)
        batches.append(dict(stage=name,targets=sorted(refs),returned=len(set(replies)&refs),
                            valid=sorted(predictions)))
    if set(inventory(ctx)[1])!=seen:
        raise ValueError("component coverage")
    return answered,batches
