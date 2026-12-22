"""Rebuild the public EAGLE trial from the four hash-pinned sources in a fresh folder."""
from pathlib import Path
import sys
from real_root import HERE,need,make,load,save_file,sha,canonical,manifest,run


def replay(sources,p):
    cfg=load(HERE/"real_freeze.json")
    p.mkdir()
    (p/"real").mkdir()
    keys=make(sources,p/"real/input")
    need(canonical(keys)==cfg["labels"] and canonical(manifest(p/"real/input"))==cfg["inputs"],"drift")
    save_file(p/"real/truth.json",keys)
    run(sources,p,sha(HERE/"real_freeze.json"))
    need(load(p/"real/summary.json")==load(HERE/"real.json"),"result drift")


if __name__=="__main__":
    replay(Path(sys.argv[1]),Path(sys.argv[2]))
