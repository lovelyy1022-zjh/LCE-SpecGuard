"""Fixture selection, real headless invocation and post-commit scoring."""
import argparse
from contextlib import contextmanager
import json
import re
import subprocess
import sys
from urllib.parse import quote
from urllib.request import urlopen

from native_worker import HERE,OUT,native,directory,need
from choose_nodes import choose
from pair_base import READ,clone,editor,load,save,sha,checked as native_record
import pair_samples
import pair_verify
from arb_journal import atomic

PREFLIGHT=READ.replace("return await state();",
    "return {state:await state(),locked:(await eda.pcb_PrimitiveComponent.getAll())"
    ".filter(c=>c.primitiveLock).map(c=>c.designator),sheets:schemas[0].page.length};")


def manifest():
    rows=json.loads((HERE/"sources.json").read_bytes())
    keys={r["key"]:r for r in rows}
    need(len(rows)==len(keys)==len({r["sha256"] for r in rows}),"repeated sample")
    for key,r in keys.items():
        need(re.fullmatch("fresh[0-9]+",key) and re.fullmatch(r"[\w.-]+/[\w.-]+",r["repo"])
             and re.fullmatch("[a-f0-9]{40}",r["pin"]),"invalid source")
        need(r["path"].endswith(".eprj2") and all(".." not in r[k].split("/")
             for k in ("license","path")),"bad member")
    return keys


def upstream(key,fetch=False):
    row=manifest()[key]
    folder=directory(key)
    for target,src,digest in [("LICENSE","license","licenseDigest"),
                              ("design.eprj2","path","sha256")]:
        path=native.isolate(folder/target)
        if fetch and not path.exists():
            folder.mkdir(parents=True,exist_ok=True)
            url="https://raw.githubusercontent.com/{}/{}/{}".format(
                row["repo"],row["pin"],quote(row[src]))
            with urlopen(url,timeout=50) as stream:
                data=stream.read(8_000_000)
            need(sha(data)==row[digest],"source mismatch")
            with path.open("xb") as f:
                f.write(data)
        data=path.read_bytes()
        need(sha(data)==row[digest],"archive drift")
    need(data.startswith(b"SQLite format 3\0"),"not native")
    return data


def ready():
    cli=pair_samples.TrialCli(tmp=directory("check")/"cli")
    report=cli.doctor()
    need(report.get("connected") and report.get("versionMatch"),"no live CLI")
    native.sessions(cli)
    return cli


def qualify(key):
    cli=ready()
    job=directory("qual_"+key)
    job.mkdir(parents=True)
    path=clone(job,upstream(key))
    with editor(cli,path) as call:
        desc=call("read_board",PREFLIGHT)
    save(job/"read.json",desc)
    native.sessions(cli)

def labels(key):
    return choose(load(directory("qual_"+key)/"read.json"),manifest()[key]["sha256"])


@contextmanager
def fixture(key):
    # Legacy adapters exist only in the injector and the post-commit grader.
    # They are never imported by the repair subprocess.
    need(key not in pair_samples.CASES,"case collision")
    old=(pair_samples.upstream,pair_verify.upstream)
    pair_samples.CASES[key]=(key,labels(key))
    pair_samples.upstream=pair_verify.upstream=upstream
    try:
        yield
    finally:
        pair_samples.upstream,pair_verify.upstream=old
        del pair_samples.CASES[key]


def run(prefix,key,probe):
    cli=ready()
    job=directory(prefix+"_"+key)
    need(not job.exists(),"use a new prefix")
    job.mkdir()
    with fixture(key):
        data=upstream(key)
        path=clone(job,data)
        print(job.name,"inject",flush=True)
        with editor(cli,path) as call:
            result=call("inject_only",pair_samples.INJECT,ops=pair_samples.defects(key))
        atomic(job,"injection",result)
        atomic(job,"blind",native_record(path))
    subprocess.run([sys.executable,"-B","-X","utf8",str(HERE/"blind_scan.py"),
                    job.name,str(int(probe))],check=True)
    native.sessions(cli)
    need((job/"result.json").exists(),"no terminal outcome")
    print(job.name,"committed",flush=True)


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("phase",choices=("qualify","run","fetch"))
    parser.add_argument("key",choices=manifest())
    parser.add_argument("--prefix",default="b1")
    parser.add_argument("--probe",action="store_true")
    args=parser.parse_args()
    need(OUT==OUT.resolve(),"output redirect")
    native.OUT=OUT
    if args.phase=="fetch":
        upstream(args.key,True)
    elif args.phase=="qualify":
        qualify(args.key)
    elif args.phase=="run":
        run(args.prefix,args.key,args.probe)


if __name__=="__main__":
    main()
