"""Post-run sensitivity audit. Only capacitor U vs u in a value may differ."""
import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from field09 import blind


def normalized(doc):
    for k,tag in (("sch","part"),("brd","element")):
        for e in doc[k].iter(tag):
            s = e.get("value","")
            if re.fullmatch("C[0-9]+",e.get("name","")) and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?UF",s):
                e.set("value",s[:-2]+"uF")
    return blind._view(doc)[0]


def audit(root):
    data = json.loads((root/"score.json").read_bytes())
    manifest = (root/"truth"/"manifest.json").read_bytes()
    if blind._digest(manifest)!=data["seal"]:
        raise ValueError("scoring inputs changed")
    cases = json.loads(manifest)
    checked = {}
    for row in data["rows"]:
        case = row["case"]
        if row["group"]!="main" or not row["boardAudit"]["written"]:
            continue
        origin = cases["cases"][case]["origin"]
        expected = blind._seal_read(root/"truth"/"originals"/origin,cases["originals"][origin])
        observed = blind._read_pair(root/"out"/case)
        fields = {"frozen":row["boardAudit"]["exact"],"board":row["board"],"kind":row["kind"]}
        for ext,raw in observed.items():
            if blind._digest(raw)!=json.loads((root/"predictions.json").read_bytes())["out/"+case+"/board."+ext]:
                raise ValueError("output drift")
        original,copy = map(blind._parse,(expected,observed))
        if (blind._view(original)[0]==blind._view(copy)[0])!=fields["frozen"]:
            raise ValueError("unexpected frozen verdict")
        checked[case] = dict(fields,normalized=normalized(original)==normalized(copy))
    return dict(written=len(checked),frozen=sum(r["frozen"] for r in checked.values()),
                normalized=sum(r["normalized"] for r in checked.values()),results=checked)


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("out",type=Path)
    a = p.parse_args()
    report = audit(a.root)
    with a.out.open("x",encoding="utf8") as f:
        json.dump(report,f,indent=2)
        f.write("\n")
    print({k:v for k,v in report.items() if k!="results"})
    print([r for r in report["results"].values() if r["normalized"]!=r["frozen"]])
