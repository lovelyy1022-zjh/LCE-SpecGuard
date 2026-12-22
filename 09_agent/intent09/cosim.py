"""Build one bounded transient deck per board. Only hashed model cards and numbers enter ngspice."""
import sys
from pathlib import Path
import math
import re
import functools

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"spice09"))
from simulator import check,digest,read,save,pack,run_deck,version
from eagle_spice import connectivity,parse_pair,serial,quantity

VENDORS={
    "semi":("https://www.onsemi.com/download/models/lib/bss138.lib",
            "3430c14c9103823af088aeb7682aa4d618816213bab7dbfcf5f2680fa8eb23c7"),
    "diode":("https://www.onsemi.com/download/models/lib/1n4148.lib",
             "f96cb71a2bb9de8848f4069cd9f14754b5182ffb39a5c4f05a25d5113784e68c")}


def models(folder):
    cards=[]
    for name,(_,sha) in VENDORS.items():
        raw=(folder/name).read_bytes()
        check(digest(raw)==sha,"manufacturer model drift")
        text=raw.decode("ascii").replace("\r","")
        first=text.index(".SUBCKT")
        last=text.index("\n.ENDS",first)
        cards.extend(text[first:text.index("\n",last+1)].splitlines())
    return tuple(cards)


def start(cards):
    return ["Coupled supply and interface transient",*cards,
            ".temp 25",".options method=gear reltol=.005 abstol=1n vntol=10u trtol=20",
            "Vtemp tref 0 25","Vgate phi 0 pulse(0 3.3 3u 10n 10n 4u 24u)",
            ".model drive nmos(level=1 vto=.8 kp=.08)",
            ".model indicator d(is=1e-18 n=2 rs=12)"]


def feed(lines,node,v):
    check(1.2<=v<=6,"rail outside scope")
    lines.extend([f"V{node} src{node} 0 {v}",f"R{node} src{node} {node} 0.75",
                  f"I{node} {node} 0 pulse(0 20m 13u 10n 10n 1u 24u)"])


def finish(lines,points):
    lines.append(".tran 40n 18u")
    keys=[]
    for k,(node,t) in enumerate(points):
        keys.append(f"m{k}")
        lines.append(f".meas tran m{k} find v({node}) at={t}u")
    lines.append(".end")
    return run_deck(lines,keys)


def rail(name):
    if name in ("GND","VSS"):
        return 0
    if name in ("VCC","VDD","VIN","VBAT"):
        return 3.3
    v=re.fullmatch(r"[+]?(\d)(?:V(\d)|([.]\d+)V|V)",name)
    if v:
        return float(v[1]+("."+v[2] if v[2] else v[3] or ""))
    return None


def refs(doc):
    parts,elements,nets,wanted,actual,pins=connectivity(doc)
    groups={}
    for n in doc["sch"].findall(".//nets/net"):
        for p in n.findall(".//pinref"):
            r=p.get("part")
            groups.setdefault(r,{}).setdefault(p.get("gate"),{})[p.get("pin")]=n.get("name")
    links={}
    for r,pad in wanted:
        links.setdefault(r,[]).append(wanted[r,pad])
    info={}
    for r,nodes in sorted(links.items()):
        part=parts[r]
        value=part.get("value","")
        pkg=elements[r].get("package") if r in elements else ""
        ds=part.get("deviceset","")
        kind=r[0] if re.fullmatch("[RC][0-9]+",r) else "C" if ds.startswith("CAP") else ""
        if not quantity(value):
            kind=""
        info[r]=dict(kind=kind,nodes=nodes,value=value,pkg=pkg,device=ds,groups=list(groups[r].values()))
    return info


def number(v):
    n=quantity(v)
    check(n is not None and 1e-15<=n<=1e10,"unsupported magnitude")
    return n


def board_deck(info,cards):
    lines=start(cards)
    names=sorted({n for x in info.values() for n in x["nodes"]})
    ids={n:"0" if rail(n)==0 else f"n{i}" for i,n in enumerate(names)}
    rails={n:rail(n) for n in names if rail(n)}
    # Generic interface stimulus. With lower local supplies the external rail is 5 V.
    if "VCC" in rails and len(rails)>1:
        rails["VCC"]=5
    for n,v in rails.items():
        feed(lines,ids[n],v)
    used={}
    pulsed=set()
    driven={}
    monitored={}
    counts={}
    def add(r,kind,s):
        used[r]=kind
        counts[kind]=counts.get(kind,0)+1
        lines.append(s)
    for i,(r,x) in enumerate(info.items()):
        groups=x["groups"]
        nodes=x["nodes"]
        if x["kind"] in ("R","C"):
            val=number(x["value"])
            for j,g in enumerate(groups):
                pair=list(g.values())
                if len(pair)!=2 or pair[0]==pair[1]:
                    continue
                a,b=pair
                kind=x["kind"]
                add(r,kind,f"{kind}p{i}g{j} {ids[a]} {ids[b]} {val:.12g}")
                if kind=="R" and ((a in rails) != (b in rails)):
                    n=b if a in rails else a
                    if rail(n) is None:
                        driven[n]=a if a in rails else b
        elif x["value"]=="BSS138":
            for j,g in enumerate(groups):
                if set(g)>={"G","D","S"}:
                    add(r,"BSS138",f"Xq{i}g{j} {ids[g['D']]} {ids[g['G']]} {ids[g['S']]} tref BSS138")
                    pulsed.add(g["S"])
                    monitored[g["D"]]=g["S"]
        elif r.startswith("D") and len(groups)==1 and set(groups[0])>={"A","C"}:
            g=groups[0]
            ends=ids[g["A"]]+" "+ids[g["C"]]
            if x["value"]=="1N4148":
                add(r,"1N4148 family",f"Xd{i} {ends} 1N4148WT")
            elif x["value"] in ("RED","GREEN"):
                add(r,"LED proxy",f"Dp{i} {ends} indicator")
        elif "NC_TRACE" in x["pkg"] and len(nodes) in (2,3):
            for j,n in enumerate(nodes[1:]):
                add(r,"jumper",f"Rj{i}g{j} {ids[nodes[0]]} {ids[n]} .025")
    for n in names:
        if rail(n) is None:
            # Numerical reference and external interface capacitance are not coverage.
            z=ids[n]
            lines.extend([f"Rb{z} {z} 0 1e9",f"Cb{z} {z} 0 80p"])
            if n in pulsed or (n in driven and n not in monitored and re.match("^(SDA|SCL|GPIO|XSHUT)",n)):
                lines.append(f"Mt{z} {z} phi 0 0 drive L=1u W=10u")
                pulsed.add(n)
    ports=sorted(pulsed|monitored.keys())
    observed=[(ids[n],t) for n in ports for t in (2.8,6.8,12.8)]
    observed.extend((ids[n],t) for n in rails for t in (2.8,13.9))
    check(rails and used,"no supported electrical domain")
    return lines,observed,dict(used=used,instances=counts,ports=ports,rails=rails,
        drive=driven,untested=sorted(set(info)-used.keys()))


@functools.lru_cache(maxsize=512)
def solve(lines,observed):
    return finish(list(lines),observed)


def cosim(info,cards):
    lines,obs,out=board_deck(info,cards)
    y=solve(tuple(lines),tuple(obs))
    out["deck"]=y["deck"]
    out["samples"]={n:[y[f"m{3*i+j}"] for j in range(3)] for i,n in enumerate(out["ports"])}
    offset=3*len(out["ports"])
    out["railSamples"]={n:[y[f"m{offset+2*i+j}"] for j in range(2)] for i,n in enumerate(out["rails"])}
    out["weak"]=[n for n,(hi,lo,up) in out["samples"].items()
                 if n in out["drive"] and (lo>.8 or min(hi,up)<.7*out["rails"][out["drive"][n]])]
    return out
