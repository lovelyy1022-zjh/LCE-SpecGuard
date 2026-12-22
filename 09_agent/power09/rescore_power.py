"""Recover a sealed run interrupted by the missing coverage Counter import."""
from bench_power import HERE,Path,sys,seal,read,check,save,grade,digest

if __name__=="__main__":
    p=Path(sys.argv[1]).resolve()
    prior=read(p/"seal.json")
    check(prior==read(HERE/"initial.json"),"original seal")
    now=seal(p)
    earlier=(HERE/"bench_power.py").read_bytes().replace(b"\r\n",b"\n").replace(
        b"from collections import Counter\n",b"",1)
    check(digest(earlier)==prior["code"]["bench_power.py"],"unexpected code change")
    prior["code"]["bench_power.py"]=now["code"]["bench_power.py"]
    check(now==prior,"other changes")
    original=read(p/"prediction-seal.json")
    (p/"seal.json").rename(p/"initial.json")
    save(p/"seal.json",now)
    result,detail=grade(p)
    check(original==result["predictions"] and now==seal(p),"drift")
    save(p/"results.json",result)
    save(p/"scored.json",detail)
    print(result["blind"]["all"],result["versioned"]["all"],result["arrays"])
