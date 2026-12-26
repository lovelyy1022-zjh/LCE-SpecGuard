"""Pure, snapshot-only diagnostics. The two catalogue labels may share a source."""
from collections import Counter
from itertools import combinations
from math import dist
from decimal import Decimal
import re

SCALE={"":0,"k":3,"K":3,"M":6,"m":-3,"u":-6,"n":-9,"p":-12}


def nominal(cell,family):
    value=(cell or "").strip().replace("μ","u").replace("µ","u")
    m=re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)([kKMmunp]?)(F|Ω|ohm)?",value)
    if not m or (m[3]=="F")!=(family=="C"):
        return None
    return Decimal(m[1]).scaleb(SCALE[m[2]])


def designation(part,kind):
    """Narrow grammars. Unsupported families abstain."""
    if kind=="R":
        code=re.fullmatch(r"MFR0W4F(\d{3})(\d)A50",part)
        if code:
            return Decimal(code[1]).scaleb(int(code[2]))
        token=re.fullmatch(r"(?:MFR-.+-|MF1/4W ±1% )(\d+[Kk])(?: STB5)?",part)
        if token:
            return nominal(token[1],"R")
    if kind=="C":
        m=re.fullmatch(r"DCS(\d{2})(\d)M[0-9A-Z]+",part)
        if m:
            return Decimal(m[1]).scaleb(int(m[2])-12)
    return None


def mismatch(item):
    kind=item["ref"][0]
    before=nominal(item["symbol"],kind)
    board=nominal(item["land"],kind)
    descr=re.search("(?:^|;)"+("阻值" if kind=="R" else "容值")+r":([^;]+);",item["desc"])
    short=item["catalogue"].split()
    if before is None or board!=before or not descr or not short:
        return None
    wanted=nominal(descr[1],kind)
    if wanted is None or not wanted>0 or wanted==before:
        return None
    if wanted!=nominal(short[0],kind) or wanted!=designation(item["part"],kind):
        return None
    return dict(ref=item["ref"],old=item["symbol"],new=descr[1])


def missing(view):
    """Detect an orphaned paired pin pattern without looking at a replacement plan."""
    used=set(view["symbols"]) & set(view["footprints"])
    holes=[]
    for prefix in ("R","C"):
        n={int(t[1:]) for t in used if re.fullmatch(prefix+r"[1-9]\d*",t)}
        if len(n)>=2 and max(n)<=5000:
            absent=set(range(1,max(n)))-n
            if len(absent)==1:
                holes.append(prefix+str(next(iter(absent))))
    bound={tuple(x) for x in view["occupied"]}
    bound.update((x,y) for x,y,_ in view["pins"])
    degree=Counter()
    for w in view["wires"]:
        p=w["line"]
        degree.update(zip(p[::2],p[1::2]))
    tails=[p for p,v in degree.items() if v==1 and p not in bound]
    track=Counter(tuple(t[k]) for t in view["tracks"] for k in ("a","b") if t["net"])
    free=[p for p,n in track.items() if n==1 and
          all(dist(p,q)>1 for q in view["padViaCenters"])]
    span={round(dist(*p["symbol"]["offsets"]),3) for p in view["templates"]}
    def aligned(points):
        return any((a[0]==b[0] or a[1]==b[1]) and round(dist(a,b),3) in span
                   for a,b in combinations(points,2))
    pair=aligned(tails)
    # A direct rail capacitor can terminate on two flags without an open wire.
    pins={(x,y) for x,y,_ in view["pins"]}
    flags=aligned([tuple(p) for p in view["occupied"] if tuple(p) not in pins
                   and degree[tuple(p)]>0])
    # Multi-terminal arrays may have no numbering hole and no named stub nets.
    def array(points):
        return any(any(v>=6 for v in Counter(round(p[i],1) for p in points).values())
                   for i in [0,1])
    multi=array(tails) and array(free)
    return dict(hints=holes,terminalPair=pair,flagPair=flags,freeEnds=len(free),array=multi,
                review=multi or bool(holes and (pair or flags)) or (pair and len(free)>=2))


def scan(view,parts):
    wrong=[]
    opens=[]
    for p in parts:
        mismatch_record=mismatch(p)
        if mismatch_record:
            wrong.append(mismatch_record)
        for number,expected,actual in p["pins"]:
            if expected and actual=="":
                opens.append(dict(ref=p["ref"],pin=number,old="",new=expected))
    return dict(wrong=wrong,opens=opens,missing=missing(view))
