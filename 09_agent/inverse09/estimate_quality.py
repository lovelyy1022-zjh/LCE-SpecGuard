"""Secondary analysis only. Measure masked nominations after the decision seal."""
from collections import Counter
from fractions import Fraction
import argparse
import json
from pathlib import Path
from meter import check, obj
from freeze_inverse import b, save, sha
from duel import final_snapshot
from nominal_engine import estimates, quantity


def compare(root):
    check(obj(root/"sealed.json")==final_snapshot(root),"seal required")
    manifest=root/"truth"/"manifest.json"
    check(sha(manifest.read_bytes())==obj(root/"freeze.json")["seal"],"originals changed")
    data=obj(manifest)
    counts={k:Counter() for k in ("common","lost")}
    for origin,files in data["originals"].items():
        pair=b._seal_read(root/"truth"/"originals"/origin,files)
        parts=b._parse(pair)["sch"].findall(".//parts/part")
        actual={p.get("name"):p.get("value") for p in parts}
        for key,case in data["cases"].items():
            if case["origin"]!=origin or case["group"]!="main":
                continue
            for site in case["sites"]:
                typ,r=site.split(":",1)
                if typ not in counts:
                    continue
                stats=counts[typ]
                stats["total"]+=1
                raw=root/"working"/key/"masked"
                if not raw.is_file():
                    continue
                refs=[row[0] for row in json.loads(obj(raw)["messages"][1]["content"])["masked"]]
                if r not in refs:
                    continue
                stats["maskedByExactRef"]+=1
                answer=obj(root/"masked-receipts"/(key+".json"))["answer"]
                guess=estimates(answer,set(refs)).get(r)
                if not guess:
                    continue
                value=quantity(actual[r],r[0])
                check(value is not None,"unparsed nominal")
                stats["usable"]+=1
                ok=Fraction(str(guess["preferred"]))==value
                stats["exact"]+=int(ok)
                stats["withinRange"]+=int(guess["low"]<=value<=guess["high"])
                if not ok and value>0 and (max(guess["preferred"],value)>=10*min(guess["preferred"],value)):
                    stats["factor10OrMore"]+=1
    return dict(inputSeal=sha((root/"sealed.json").read_bytes()),
                counts={k:dict(v) for k,v in counts.items()})


if __name__=="__main__":
    cli=argparse.ArgumentParser()
    cli.add_argument("root",type=Path)
    cli.add_argument("--export",type=Path)
    args=cli.parse_args()
    out=compare(args.root)
    print(out["counts"])
    if args.export:
        check(not args.export.exists(),"existing export")
        save(args.export,out)
