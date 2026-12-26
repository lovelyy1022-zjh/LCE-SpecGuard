"""Optional independent mask for physical outliers. Do not auto-correct from this signal."""
from collections import defaultdict
from pathlib import Path
import re
import sys

from anchors import parse_pair, electrical_data, features, rail, number
from inspector import inspect, nominal


def norm(net):
    """Conservative pairing of numbered channels and complementary inputs."""
    name=net.upper()
    if rail(net) is not None:
        return name
    if re.fullmatch(r"X(?:IN|OUT|I|O|1|2)",name):
        return "CRYSTAL"
    return re.sub(r"(?:\d+(?=_|$)|[+-]$)","#",name)


def evidence(info):
    peers=defaultdict(list)
    alerts=set()
    for r,x in info.items():
        if x["kind"] not in ("R","C") or len(x["nodes"])!=2 or nominal(x["kind"],x["device"]):
            continue
        value=number(x["value"])
        nets=x["nodes"]
        supply=[n for n in nets if rail(n) is not None]
        sig=[n for n in nets if n not in supply]
        group=tuple(sorted(norm(n) for n in nets))
        # Screen a strong within-board imbalance only with independent support
        # from at least two same-package peers. Unusual values remain reviewable.
        pool=[number(a["value"]) for k,a in info.items() if k!=r and a["kind"]==x["kind"]
              and a["pkg"]==x["pkg"] and len(a["nodes"])==2]
        if len(pool)>=2 and max(pool)/min(pool)<=1.05 and (
                value>10*max(pool) or value<.1*min(pool)) and x["kind"]=="R":
            alerts.add("bias outlier:"+r)
        if len(set(nets))==2:
            peers[x["kind"],x["pkg"],group].append((r,value))
        if x["kind"]=="R" and len(sig)==1:
            attached=[(k,v) for k,v in info.items() if k!=r and sig[0] in v["nodes"]]
            if len(attached)==1:
                dev=attached[0][1]
                if "LED" in (dev["device"]+" "+dev["pkg"]).upper() and len(dev["nodes"])==2:
                    # An LED on a declared rail, allowing a range of possible Vf.
                    ends=[rail(n) for n in [*nets,*dev["nodes"]] if rail(n) is not None]
                    if len(ends)==2 and min(ends)==0 and max(ends)>1.5:
                        lo=max(0,max(ends)-3.2)/value
                        hi=(max(ends)-1.5)/value
                        if hi<.00005 or lo>.02:
                            alerts.add("indicator current:"+r)
        if x["kind"]=="C" and len(sig)==1 and rail(supply[0])==0 and norm(sig[0])=="CRYSTAL":
            if value<1e-12 or value>100e-12:
                alerts.add("crystal load range:"+r)
    for (kind,pkg,family),items in peers.items():
        if len(items)<2 or not any("#" in s or s=="CRYSTAL" for s in family):
            continue
        # A shared package and channel pattern support review, never an automatic value veto.
        ranked=sorted(items,key=lambda q:q[1])
        low,high=ranked[0],ranked[-1]
        if high[1]/low[1]>=(3 if "CRYSTAL" in family else 10):
            alerts.add("channel asymmetry:"+low[0]+","+high[0])
    return sorted(alerts)


def screen(damaged,saved):
    base=inspect(damaged,saved,())
    if base["blocks"]:
        return base
    result=evidence(features(electrical_data(parse_pair(saved))))
    return dict(blocks=[],concerns=sorted(set(base["concerns"])|set(result)))


if __name__=="__main__":
    import json
    from bench import read_pair
    print(json.dumps(screen(read_pair(Path(sys.argv[1])),read_pair(Path(sys.argv[2]))),indent=2))
