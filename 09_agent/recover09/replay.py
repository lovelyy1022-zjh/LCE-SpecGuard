"""Post-development replay of the conservative daily entry point, with a separate seal."""
import sys
from pathlib import Path
from bench import stamp,manifest,pack,read,save,check,digest,read_pair,models,fingerprint,total,HERE
from safe_review import review


def run(root):
    check(stamp(root)==read(root/"seal.json"),"original inputs changed")
    cards=models(root/"models")
    out=root/"replay"
    out.mkdir()
    for i,d in enumerate(sorted((root/"inputs").iterdir())):
        folder=out/d.name
        folder.mkdir()
        report=review(read_pair(d),cards,folder/"saved")
        save(folder/"report.json",report)
        if i%40==0:
            print(i+1,flush=True)
    sha=digest(pack(manifest(out)))
    rows=[]
    for key,x in read(root/"labels.json").items():
        d=out/key
        y=read(d/"report.json")
        sites=x["sites"]
        found=sorted(y["findings"])
        written=y["written"]
        fixed=bool(sites) and written and found==sites and not y["residual"] and (
            fingerprint(read_pair(d/"saved"))==x["gold"])
        rows.append(dict(key=key,kind=x["kind"],board=x["board"],sites=sites,found=found,
            written=written,correct=bool(found)==bool(sites),fixed=fixed,failed=False))
    result=dict(all=total(rows),kind={k:total([r for r in rows if r["kind"]==k])
            for k in sorted({r["kind"] for r in rows})},predictions=sha,
            policy=digest((HERE/"safe_review.py").read_bytes().replace(b"\r\n",b"\n")))
    check(stamp(root)==read(root/"seal.json") and sha==digest(pack(manifest(out))),"post-run drift")
    save(root/"replayed.json",rows)
    save(root/"daily.json",result)
    print(result["all"])


if __name__=="__main__":
    run(Path(sys.argv[1]).resolve())
