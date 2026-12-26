"""Bounded anonymous proposal, no project names, net names or coordinates."""
import json
from pathlib import Path
import re
import sys
import field_request as api


def trace(data):
    if set(data)!={"snapshot","openTracks","candidates"} or not re.fullmatch("[0-9a-f]{64}", data["snapshot"]):
        raise ValueError("bad trace summary")
    if type(data["openTracks"])!=int or not 0 <= data["openTracks"] <= 500:
        raise ValueError("bad count")
    flags = ("sameNet","sameLayer","sameWidth","freeEnds","collinear")
    sizes = ("gapMil","widthMil","drcTracks")
    for x in data["candidates"]:
        if (set(x)!={"id",*flags,*sizes} or not re.fullmatch("[0-9a-f]{16}",x["id"])
                or not all(type(x[k]) is bool for k in flags)
                or not all((k=="widthMil" and not x["sameWidth"] and x[k] is None)
                           or (type(x[k]) in (int,float) and 0 <= x[k]<1000000) for k in sizes)):
            raise ValueError("bad candidate")
    return api.payload(data,True)


def run(folder, live=False):
    raw = trace(json.loads((folder/"candidates.json").read_bytes()))
    row = api.one(folder/"trace-receipt.json",raw,live)
    if row["answer"]:
        with (folder/"gpt.json").open("x", encoding="utf8") as f:
            f.write(api.dump(row["answer"]))
    print(folder.name,api.sol.cost([row["usage"]]),"actions",len((row["answer"] or {}).get("actions",[])))


if __name__=="__main__":
    p = api.argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("folder",type=Path)
    p.add_argument("--send-one",action="store_true")
    args = p.parse_args()
    run(args.folder,args.send_one)
