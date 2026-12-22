"""Retrieve only pinned CAD pairs and the model files needed by the blind benchmark."""
from pathlib import Path
import sys
from urllib.parse import quote
from recover import HERE,read
from power import MODELS
from fetch_power import download


def fetch(root):
    root.mkdir()
    (root/"models").mkdir()
    for name,sha in MODELS.items():
        download("https://www.onsemi.com/download/models/lib/"+name+".lib",root/"models"/name,sha)
    for file,folder in (("boards.json",root),("confirm_boards.json",root/"confirm")):
        dest=folder/"sources"
        dest.mkdir(parents=True)
        for i,b in enumerate(read(HERE/file)):
            prefix="https://raw.githubusercontent.com/{repo}/{commit}/".format(**b)
            for ext,sha in b["files"].items():
                download(prefix+quote(b["stem"]+"."+ext),dest/f"p{i}.{ext}",sha)


if __name__=="__main__":
    fetch(Path(sys.argv[1]))
