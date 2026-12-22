"""Materialize just eight pinned XML blobs from four local git repositories."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

from analog_net import need
from eagle_copy import REGISTRY, mapping


def stage(repos,dest):
    need(not dest.exists(),"destination exists")
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        work = Path(tmp)/"sources"
        work.mkdir()
        for i,(repo,entry) in enumerate(zip(repos,REGISTRY,strict=True)):
            raw = {}
            for ext,digest in entry["files"].items():
                obj = entry["revision"]+":"+entry["stem"]+"."+ext
                raw[ext] = subprocess.check_output(["git","-C",str(repo),"cat-file","blob",obj])
                need(sha256(raw[ext]).hexdigest()==digest,"unexpected source")
                (work/f"p{i}.{ext}").write_bytes(raw[ext])
            print(entry["repo"],len(mapping(raw)[2]),"connected contacts")
        work.rename(dest)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("clones",nargs=len(REGISTRY),type=Path)
    args = parser.parse_args()
    stage(args.clones,args.output)
