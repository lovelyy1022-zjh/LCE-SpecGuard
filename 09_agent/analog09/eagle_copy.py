"""Paired EAGLE XML audit and transactional value edits. Never rewrite a source project."""
from pathlib import Path
import hashlib
import re
import tempfile
import xml.etree.ElementTree as ET

from analog_net import HERE, need, parse, evaluate, passing, plan, verify_edit

REGISTRY = parse((HERE/"boards.json").read_bytes())
TAGS = {"sch":"part","brd":"element"}


def original(folder,index):
    raw = {ext:(folder/f"p{index}.{ext}").read_bytes() for ext in TAGS}
    need({k:hashlib.sha256(v).hexdigest() for k,v in raw.items()}==REGISTRY[index]["files"],
         "source hash mismatch")
    return raw


def unique(pairs):
    items = list(pairs)
    need(len(items)==len(dict(items)),"ambiguous XML mapping")
    return dict(items)


def mapping(raw):
    for data in raw.values():
        need(len(data)<8_000_000 and b"<!ENTITY" not in data.upper(),"unexpected XML")
    sch,brd = [ET.fromstring(raw[k]) for k in TAGS]
    parts = unique((x.get("name"),x) for x in sch.findall(".//parts/part"))
    elements = unique((x.get("name"),x) for x in brd.findall(".//elements/element"))
    library = unique(((lib.get("name"),ds.get("name"),dev.get("name")),dev)
                     for lib in sch.findall(".//schematic/libraries/library")
                     for ds in lib.findall("./devicesets/deviceset") for dev in ds.findall("./devices/device"))
    signals = {}
    for net in sch.findall(".//nets/net"):
        for pin in net.findall(".//pinref"):
            ref = pin.get("part")
            p = parts[ref]
            dev = library[p.get("library"),p.get("deviceset"),p.get("device")]
            if dev.get("package") is None:
                continue
            need(elements[ref].get("package")==dev.get("package"),"package mismatch")
            contact, = [x for x in dev.findall("./connects/connect")
                        if x.get("gate")==pin.get("gate") and x.get("pin")==pin.get("pin")]
            for pad in contact.get("pad").split():
                need(signals.setdefault((ref,pad),net.get("name"))==net.get("name"),"two nets on one pad")
    layout = unique(((t.get("element"),t.get("pad")),s.get("name"))
                    for s in brd.findall(".//signals/signal") for t in s.findall("contactref"))
    need(signals and layout==signals,"schematic/PCB mismatch")
    return parts,elements,layout


def patch(raw,ref,old,new):
    need(re.fullmatch(r"[RC][0-9]+",ref) and old!=new,"invalid part change")
    need(re.fullmatch(r"[-A-Za-z0-9. /%()µ]+",new),"invalid value")
    result = {}
    for ext,tag in TAGS.items():
        pattern = (b'(<'+tag.encode()+br'\b[^>]*\bname="'+ref.encode()+
                   br'"[^>]*?\bvalue=")'+re.escape(old.encode())+b'(")')
        result[ext],count = re.subn(pattern,lambda m:m[1]+new.encode()+m[2],raw[ext])
        need(count==1,"ambiguous target or value drift")
    return result


def write_pair(folder,raw):
    for k,v in raw.items():
        (folder/("project."+k)).write_bytes(v)


def read_pair(folder):
    return {k:(folder/("project."+k)).read_bytes() for k in TAGS}


def quantity(text):
    m = re.fullmatch(r"([0-9]+(?:[.][0-9]+)?)([kKnuµ]?)(?:F)?(?: 1%|/1% [(]PT2512FK-070R1L[)])?",text)
    need(m is not None,"unsupported value")
    return float(m[1])*{"":1,"K":1e3,"k":1e3,"n":1e-9,"u":1e-6,"µ":1e-6}[m[2]]


def project(raw,spec,ref):
    parts,elements,layout = mapping(raw)
    values = {}
    for key in spec["refs"]:
        text = parts[key].get("value")
        need(text==elements[key].get("value"),"BOM mismatch")
        nodes = [net for (r,pad),net in sorted(layout.items()) if r==key]
        need(len(nodes)==2,"two-terminal part required")
        values[key] = dict(kind=key[0],nodes=nodes,value=quantity(text),tol=0.01 if key[0]=="R" else 0.10)
    values.update(spec.get("fixture",{}))
    data = dict(parts=values,rails={"GND":0,**spec["rails"]},loads=spec.get("loads",{}),
                checks={"spec":spec["check"]},allow={ref:[quantity(v) for v in spec["stock"][ref]]})
    return data,parts[ref].get("value"),len(layout)


def repair(raw,spec,ref,dest,postcheck=verify_edit):
    """Only the faulty pair and an independent test fixture/catalogue are inputs."""
    before,text,count = project(raw,spec,ref)
    action,change = plan(before)
    need(not dest.exists(),"output exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        work = Path(temp)/"checked"
        work.mkdir()
        write_pair(work,raw)
        if change:
            key,value = change
            label, = [s for s in spec["stock"][key] if quantity(s)==value]
            candidate = patch(raw,key,text,label)
            write_pair(work,candidate)
            persisted = read_pair(work)
            after,new,pads = project(persisted,spec,ref)
            postcheck(before,after,change)
            need(new==label and count==pads and patch(persisted,key,label,text)==raw,"collateral edit")
            action = "repaired"
        else:
            need(read_pair(work)==raw,"unauthorized change")
        work.rename(dest)
    return dict(action=action,contacts=count,initial=evaluate(before)["spec"]["state"])
