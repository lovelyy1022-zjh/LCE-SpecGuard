"""Download only the pinned schematic/layout pairs to a fresh local trial directory."""
from pathlib import Path
import sys
from urllib.request import urlopen
from urllib.parse import quote
from cosim import VENDORS,HERE,read,check,digest


def fetch(folder):
    folder.mkdir()
    (folder/"models").mkdir()
    for name,(url,sha) in VENDORS.items():
        with urlopen(url,timeout=90) as r:
            data=r.read(500000)
        check(digest(data)==sha,"model changed")
        (folder/"models"/name).write_bytes(data)
    out=folder/"sources"
    out.mkdir()
    for i,entry in enumerate(read(HERE/"boards.json")):
        for ext in ("sch","brd"):
            url="https://raw.githubusercontent.com/{repo}/{commit}/".format(**entry)+quote(entry["stem"]+"."+ext)
            with urlopen(url,timeout=150) as response:
                data=response.read(8000000)
            check(digest(data)==entry["files"][ext],"unexpected source bytes")
            (out/f"p{i}.{ext}").write_bytes(data)


if __name__=="__main__":
    fetch(Path(sys.argv[1]))
