"""Offline scheduling alternative to field_run predict. Uses identical frozen functions.

Never reads test labels. A completed receipt is verified against the frozen prompt
before entering the copy transaction. No model requests and no partial scoring.
"""
from concurrent.futures import ProcessPoolExecutor
import argparse
from pathlib import Path
import time

from field_run import plan, inventory, publish, payload, analyze, read, one, save


def process(root, name, raw):
    data = read(root/"inbox"/name)
    if raw!=payload(analyze(data)[0]):
        raise ValueError("prompt drift")
    receipt = one(root/"receipts"/(name+".json"),raw,False)
    publish(data,receipt["answer"],root/"out"/name)


def consume(root, timeout=1800, workers=2):
    jobs = plan(root)
    (root/"out").mkdir()
    deadline = time.monotonic()+timeout
    with ProcessPoolExecutor(max_workers=workers) as pool:
        active = {}
        finished = set()
        while len(finished)<len(jobs):
            for name,f in list(active.items()):
                if f.done():
                    f.result()
                    finished.add(name)
                    del active[name]
                    if len(finished)%10==0:
                        print("persisted",len(finished),flush=True)
            for name,raw in jobs.items():
                if name in active or name in finished:
                    continue
                p = root/"receipts"/(name+".json")
                if p.is_file() and time.time()-p.stat().st_mtime>=1:
                    active[name] = pool.submit(process,root,name,raw)
            if time.monotonic()>deadline:
                raise TimeoutError("no scoring before completion")
            time.sleep(1)
    if plan(root)!=jobs:
        raise ValueError("plan drift")
    save(root/"predictions.json",inventory(root))


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root",type=Path)
    args = parser.parse_args()
    consume(args.root)
