"""Retrieve only the pinned EAGLE pairs and approved onsemi model libraries."""
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote
from power import HERE,MODELS,check,digest,read


def download(url,dest,sha):
    data=subprocess.check_output(["curl","--fail","--location","--silent","--show-error",
        "--proto","=https","--max-time","120","--max-filesize","8000000",url],timeout=135)
    check(digest(data)==sha,"content drift")
    with dest.open("xb") as f:
        f.write(data)


def fetch(p):
    p.mkdir()
    (p/"sources").mkdir()
    (p/"models").mkdir()
    for name,sha in MODELS.items():
        download("https://www.onsemi.com/download/models/lib/"+name+".lib",p/"models"/name,sha)
    for i,board in enumerate(read(HERE/"boards.json")):
        for prefix,entry in (("h",board["history"]),("p",board)):
            base="https://raw.githubusercontent.com/"+board["repo"]+"/"+entry["commit"]+"/"
            for ext,sha in entry["files"].items():
                download(base+quote(entry["stem"]+"."+ext),p/"sources"/f"{prefix}{i}.{ext}",sha)


if __name__=="__main__":
    fetch(Path(sys.argv[1]))
