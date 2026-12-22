"""Preseal private cases, then compare two byte-only predictors and grade saved XML."""
from collections import Counter
import re
import sys
import math
from pathlib import Path
from urllib.parse import quote

from modules import HERE, classify, number, rail
from functional import review
from safe_review import review as baseline
from bench import (variants, save, read, read_pair, pack, models, version, score, total,
                   check, digest, manifest, fingerprint, parse_pair, electrical_data,
                   serial, features, maps, library)
from power import MODELS
from fetch_power import download
from residual import xy


def fetch(root):
    root.mkdir()
    (root/"sources").mkdir()
    (root/"models").mkdir()
    for name, sha in MODELS.items():
        download("https://www.onsemi.com/download/models/lib/"+name+".lib", root/"models"/name, sha)
    for i, b in enumerate(read(HERE/"boards.json")):
        base = "https://raw.githubusercontent.com/{repo}/{commit}/".format(**b)
        for k, sha in b["files"].items():
            download(base + quote(b["stem"]+"."+k), root/"sources"/f"p{i}.{k}", sha)


def family(n):
    if rail(n) is not None:
        return "ground" if not rail(n) else "supply"
    return re.sub(r"[0-9]+", "#", re.sub("SDA|SCL", "I2C", n.upper()))


def motifs(info):
    roles = classify(info)
    shapes = {r:(x["kind"], tuple(sorted(map(family, x["nodes"]))))
              for r,x in info.items() if r in roles}
    counts = Counter(shapes.values())
    freqs = Counter((info[r]["kind"], role) for r,role in roles.items())
    return {r:dict(unique=counts[shapes[r]] == 1,
                   isolated=counts[shapes[r]] == 1 and freqs[info[r]["kind"], role] == 1,
                   fixedLibrary=bool(library(info[r])), role=role) for r,role in roles.items()}


def cases(data, i):
    for kind, pair, sites in variants(data, 170+i):
        yield kind, pair, sites
        if kind == "lost-open":
            d = parse_pair(pair)
            info = features(electrical_data(d))
            a,b,*_ = maps(d)
            other = [r for r,x in info.items() if x["kind"] and len(x["nodes"]) == 2 and
                     not any(k.startswith("open:"+r+".") for k in sites)]
            if other:
                ref = sorted(other)[0]
                val = a[ref].get("value")
                b[ref].set("value", "330" if number(val) != 330 else "470")
                yield "triple", serial(d), sites+["value:"+ref]


def seal(root):
    files = ["boards.json","trial.py","modules.py","slots.py","functional.py","protocol.md",
             "../recover09/bench.py","../recover09/recover.py","../recover09/residual.py",
             "../recover09/safe_review.py","../power09/power.py","../power09/engine.py",
             "../power09/guard_power.py","../power09/bench_power.py","../intent09/cosim.py",
             "../intent09/intent.py","../spice09/simulator.py","../spice09/eagle_spice.py"]
    return dict(code={f:digest((HERE/f).read_bytes().replace(b"\r\n", b"\n")) for f in files},
                simulator=version(), labels=digest((root/"labels.json").read_bytes()),
                cases=len(list((root/"inputs").iterdir())),
                **{k:digest(pack(manifest(root/k))) for k in ("sources","models","inputs")})


def freeze(root):
    (root/"inputs").mkdir()
    labels = {}
    for i,b in enumerate(read(HERE/"boards.json")):
        data = {k:(root/"sources"/f"p{i}.{k}").read_bytes() for k in ("sch","brd")}
        check({k:digest(v) for k,v in data.items()} == b["files"], "source drift")
        doc = parse_pair(data)
        info = features(electrical_data(doc))
        original = fingerprint(data)
        motif = motifs(info)
        for kind,pair,sites in cases(data,i):
            key = digest(pair["sch"]+pair["brd"])[:20]
            folder = root/"inputs"/key
            folder.mkdir()
            for k,v in pair.items():
                (folder/("project."+k)).write_bytes(v)
            record = dict(board=i, kind=kind, sites=sorted(sites), gold=original if sites else fingerprint(pair))
            if kind in ("lostR","lostC"):
                ref = sites[0][5:]
                x = info[ref]
                record.update(motif[ref], target=dict(kind=x["kind"], package=x["pkg"], nets=sorted(x["nodes"]),
                    value=number(x["value"]), sch=xy(doc["sch"].find(f".//instance[@part='{ref}']")),
                    brd=xy(doc["brd"].find(f".//elements/element[@name='{ref}']"))))
            labels[key] = record
        print("sealed board", i, len(labels), flush=True)
    save(root/"labels.json", labels)
    save(root/"seal.json", seal(root))


def predict(root):
    cards = models(root/"models")
    out = root/"predictions"
    out.mkdir()
    for i,path in enumerate(sorted((root/"inputs").iterdir())):
        data = read_pair(path)
        for arm, fn in (("baseline", baseline), ("candidate", review)):
            d = out/arm/path.name
            d.mkdir(parents=True)
            try:
                report = fn(dict(data), cards, dest=d/"saved")
            except Exception as e:
                print("failure", path.name, arm, type(e).__name__, str(e)[:100], flush=True)
                report = dict(findings={}, written=False, failed=True)
            save(d/"report.json", report)
        if i%10 == 0:
            print("predicted", i+1, flush=True)
    save(root/"prediction-seal.json", dict(sha=digest(pack(manifest(out)))))


def compare_site(target, slots):
    def match(s):
        return (s["brd"] is not None and all(s[k] == target[k] for k in ("kind","package","nets"))
                and all(math.dist(target[k], s[k]) < .0002 for k in ("sch","brd")))
    hits = [s for s in slots if match(s)]
    passing = any(t["passed"] and math.isclose(t["value"], target["value"])
                  for s in hits for t in s["test"]["trials"])
    return dict(anchor=bool(hits), unambiguous=bool(hits) and len(slots)==1, passing=passing,
                probed=any(s["test"]["trials"] for s in slots), proposed=any(s["proposal"] for s in slots))


def grade(root):
    summary, detail = score(root)
    labels = read(root/"labels.json")
    for arm, rows in detail.items():
        count = Counter()
        coverage = {}
        for row in rows:
            key = row["key"]
            meta = labels[key]
            y = read(root/"predictions"/arm/key/"report.json")
            row["iterations"] = len(y.get("steps", []))
            if row["kind"] == "clean":
                count.update(y.get("modules", {}).values())
                source = {k:(root/"sources"/("p"+str(row["board"])+"."+k)).read_bytes() for k in ("sch","brd")}
                connected = features(electrical_data(parse_pair(source)))
                used = y.get("simulation", {}).get("used", {})
                coverage[str(row["board"])] = dict(used=len(connected.keys() & used.keys()), all=len(connected))
            if "target" in meta:
                row.update({k:meta[k] for k in ("unique","isolated","fixedLibrary","role")})
                row.update(compare_site(meta["target"], y.get("slots", [])))
        summary[arm]["nominal"] = coverage
        summary[arm]["modules"] = dict(count)
        def subset(items):
            return dict(**total(items), **{k:sum(x[k] for x in items)
                          for k in ("anchor","passing","probed","unambiguous","proposed")})
        unique = [x for x in rows if x.get("unique")]
        summary[arm]["unique"] = subset(unique)
        summary[arm]["isolated"] = subset([x for x in unique if x["isolated"]])
        for fixed in (False,True):
            summary[arm]["library" if fixed else "generic"] = subset([x for x in unique if x["fixedLibrary"]==fixed])
        summary[arm]["iterations"] = dict(Counter(str(x["iterations"]) for x in rows))
    return summary, detail


if __name__ == "__main__":
    _, mode, work = sys.argv
    root = Path(work).resolve()
    if mode == "fetch":
        fetch(root)
    elif mode == "freeze":
        freeze(root)
    else:
        check(mode in ("run","verify") and seal(root) == read(root/"seal.json"), "trial drift")
        if mode == "run":
            predict(root)
        summary, detail = grade(root)
        check(seal(root) == read(root/"seal.json"), "drift after scoring")
        if mode == "run":
            save(root/"results.json", summary)
            save(root/"scored.json", detail)
        else:
            check(summary == read(root/"results.json") and detail == read(root/"scored.json"), "score drift")
        print(summary["baseline"]["all"], summary["candidate"]["all"])
