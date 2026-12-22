"""Independent multichannel holdout with 10 mV nominal captures."""
from random import Random
from copy import deepcopy
from cosim import start,feed,solve,check

OPTIONS={"r":[2200,4700,10000],"pF":[47,120,220],"fet":[True,False],"reversed":[True,False]}
TIMES=(2.5,6.8,7.3,8,10,16)


def capture(channels,cards):
    lines=start(cards)
    feed(lines,"bus",3.3)
    obs=[]
    for i,c in enumerate(channels):
        check(set(c)==OPTIONS.keys() and all(v in OPTIONS[k] for k,v in c.items()),"invalid channel")
        node=f"o{i}"
        lines.extend([f"Rp{i} bus {node} {c['r']}",f"Cp{i} {node} 0 {c['pF']}p"])
        if c["fet"]:
            lines.append(f"Xq{i} {node} phi 0 tref BSS138")
        pins=node+" 0" if c["reversed"] else "0 "+node
        lines.append(f"Xd{i} {pins} 1N4148WT")
        obs.extend((node,t) for t in TIMES)
    out=solve(tuple(lines),tuple(obs))
    return [[round(100*out[f"m{i*len(TIMES)+j}"]) for j in range(len(TIMES))]
            for i in range(len(channels))]


def generate(cards):
    rng=Random(22612277)
    seen=set()
    for i in range(48):
        while True:
            clean=[dict(r=rng.choice(OPTIONS["r"]),pF=rng.choice(OPTIONS["pF"]),fet=True,reversed=False)
                   for _ in range(rng.randint(2,4))]
            signature=tuple((c["r"],c["pF"]) for c in clean)
            if signature not in seen:
                break
        seen.add(signature)
        faulty=deepcopy(clean)
        sites=[]
        for j in rng.sample(range(len(clean)),i%3):
            k=rng.choice(list(OPTIONS))
            faulty[j][k]=rng.choice([v for v in OPTIONS[k] if v!=clean[j][k]])
            sites.append(f"{j}/{k}")
        yield dict(channels=faulty,target=capture(clean,cards)),dict(sites=sorted(sites),clean=clean)


def error(actual,expected):
    return max(abs(a-b) for a,b in zip(actual,expected,strict=True))


def restore(sample,cards):
    channels=sample["channels"]
    observed=capture(channels,cards)
    proposal=deepcopy(channels)
    flags=[]
    for i,(c,target) in enumerate(zip(channels,sample["target"],strict=True)):
        if error(observed[i],target)<=2:
            continue
        choices=[]
        for k,values in OPTIONS.items():
            for v in values:
                if v!=c[k]:
                    alt=dict(c,**{k:v})
                    if error(capture([alt],cards)[0],target)<=3:
                        choices.append((k,alt))
        if len(choices)==1:
            k,proposal[i]=choices[0]
            flags.append(f"{i}/{k}")
        else:
            flags.append(f"{i}/unknown")
    after=capture(proposal,cards)
    fit=all(error(a,b)<=2 for a,b in zip(after,sample["target"],strict=True))
    return dict(sites=sorted(flags),fit=fit,result=proposal if fit else channels)
