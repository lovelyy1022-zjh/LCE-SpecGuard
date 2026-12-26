"""Parse one nominal plus explicit qualifiers. Never choose between nominal alternatives."""
from copy import deepcopy
from decimal import Decimal
import re

from limit_fixture import need
from arb_gate import diagnose,project,active,own,tagged,protect,nets,checks
from rescan_run import parts
from rescan_solver import designation,nominal


def parse(value,kind):
    if not isinstance(value,str):
        return None
    token=value.strip().replace("μ","u").replace("µ","u")
    if kind not in ("C","R"):
        return None
    m=re.fullmatch(r"(\d+(?:\.\d+)?\s*[pkKMmun]?\s*(?:F|Ω|ohm)?)(.*)",token)
    if not m or (m[2] and m[2][0] not in "/,±+ " and not m[1].endswith(" ")):
        return None
    raw=m[1].replace(" ","")
    v=nominal(raw,kind)
    if v is None or v<=0:
        return None
    rest=m[2].strip()
    qualifiers={}
    while rest:
        if rest[0] in "/,":
            rest=rest[1:].lstrip()
        q=re.match(r"(?:±|\+/-)?(\d+(?:\.\d+)?)\s*(%|[mM]?W|V)(?=$|[\s/,])",rest)
        if not q or q[2] in qualifiers:
            return None
        if q[2]!="%" and not q[0][0].isdigit():
            return None
        if q[2]=="%" and Decimal(q[1])>100:
            return None
        qualifiers[q[2]]=q[1]
        rest=rest[q.end():].strip()
    return v


def disagree(row,others):
    ref=row["ref"]
    code=ref[0]
    actual=parse(row["symbol"],code)
    if actual is None or actual!=parse(row["land"],code) or row["land"]!=row["symbol"]:
        return None
    title=row["catalogue"].split()
    tag=re.search(r"(?:^|;)"+("阻值" if code=="R" else "容值")+r":([^;]+);",row["desc"])
    if not title or not tag:
        return None
    wanted=parse(tag[1],code)
    if not wanted or wanted==actual or wanted!=parse(title[0],code):
        return None
    peer=[o for o in others if o["ref"]!=ref and o["part"]==row["part"] and o["ref"][0]==code
          and o["desc"]==row["desc"] and o["catalogue"]==row["catalogue"]]
    if any(not o["symbol"] or o["symbol"]!=o["land"] or
           parse(o["symbol"],code)!=wanted for o in peer):
        return None
    labels={o["symbol"] for o in peer}
    part=designation(row["part"] or "",code)
    if part is not None and part!=wanted:
        return None
    if part is None and (not row["part"] or len(labels)!=1):
        return None
    return dict(ref=ref,old=row["symbol"],new=next(iter(labels)) if len(labels)==1 else tag[1],
                witness="code" if part is not None else "matching part")


def pin_scan(state):
    """Only detached pads, corroborated by ID, sibling pin and netlist continuity."""
    opens=[]
    board=state["pcb"]
    for b in board["components"]:
        ref=b.get("designator") or ""
        if not re.fullmatch(r"[RC]\d+",ref) or len(b.get("pads",[]))!=2:
            continue
        attr=tagged(state["attrs"],ref)
        uid=attr.get("uniqueId")
        rows=[x for x in state["sch"]["netlist"]["rows"] if x["designator"]==ref]
        if not uid or len(rows)!=2 or not all(x["uniqueId"]==uid and x["net"] for x in rows):
            continue
        def mapping(entries,key):
            return {str(x[key]):x["net"] or "" for x in entries}
        nets=mapping(rows,"pinNumber")
        pads=mapping(b["pads"],"padNumber")
        if len(nets)!=2 or pads.keys()!=nets.keys() or pads!=mapping(own(board,b),"padNumber"):
            continue
        for pin,net in pads.items():
            if not net and all(pads[k]==v for k,v in nets.items() if k!=pin):
                opens.append(dict(ref=ref,pin=pin,old="",new=nets[pin]))
    return dict(opens=opens,wrong=[],actions=[],missing=dict(review=False))


def dangling_review(state):
    """Independent advisory only. Evidence does not identify a unique component."""
    wires={w["primitiveId"] for w in state["sch"]["wires"]}
    names={p.get("name") for v in state["erc"]["violations"] if v["rule"]=="SHOWDANDLING"
           for p in v["primitives"] if p["primitiveId"] in wires and p.get("name")}
    routed={line["net"] for line in state["pcb"]["lines"]}
    # Several schematic dangling nets that each now terminate on only one pad.
    # Suppress intended test stubs with more than one valid board endpoint.
    return sum(sum(p["net"]==net for p in state["pcb"]["pads"])==1
               for net in names & routed)


def inspect(state,pin_only=False):
    if pin_only:
        return pin_scan(state)
    report=diagnose(state)
    visible=parts(state)
    report["wrong"]=[entry for r in visible if (entry:=disagree(r,visible))]
    return report


def predict(state,report):
    expected=deepcopy(state)
    refs=set()
    for group in ("wrong","opens"):
        need(len(report[group])<=1,"multiple competing edits")
        for p in report[group]:
            ref=p["ref"]
            need(ref not in refs,"overlapping edits")
            refs.add(ref)
            if group=="wrong":
                s=tagged(expected["sch"]["components"],ref)
                b=tagged(expected["attrs"],ref)
                need(p["old"]==s["value"]==b["value"],"stale nominal")
                s["value"]=s["otherProperty"]["Value"]=b["value"]=p["new"]
            else:
                body=tagged(expected["pcb"]["components"],ref)
                for group_pads in (own(expected["pcb"],body),body["pads"]):
                    pad,=[x for x in group_pads if str(x["padNumber"])==p["pin"]]
                    need(not pad["net"] and p["new"],"pad changed")
                    pad["net"]=p["new"]
    return expected


def check_pair(state,observed,report,pin_only=False):
    need(report==inspect(state,pin_only),"input decisions changed")
    protect(predict(state,report),observed,set())
    need(nets(observed)==nets(state),"unexpected schematic change")
    need(all(x<=y for x,y in zip(checks(observed),checks(state))),"new DRC/ERC")
    follow=inspect(observed,pin_only)
    need(not follow["wrong"] and not follow["opens"],"residual edit")
    return follow
