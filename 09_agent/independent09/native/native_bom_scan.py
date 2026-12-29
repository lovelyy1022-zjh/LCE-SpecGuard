"""Native R/C scan using only a reopened design and its published assembly list."""
import csv
import io
import json
import re
import sys
from hashlib import sha256

PATH="hardware/nes-rom-reader-BOM.csv"
SHA="ee2adb7699b513dd16047097eaaf854c91d56d75f13db79fb4dea48acf2fa132"


def require(condition,message):
    if not condition:
        raise ValueError(message)


def parts(data):
    require(sha256(data).hexdigest()==SHA,"unverified vendor list")
    return parse(data.decode("utf-16"))


def parse(data):
    catalog={}
    stock={}
    for row in csv.DictReader(io.StringIO(data),delimiter="\t"):
        refs=[x.strip() for x in row["Designator"].split(",")]
        require(len(refs)==int(row["Quantity"]) and all(refs),"inconsistent quantity")
        supplier=row["Supplier Part"]
        meta=tuple(row[k] for k in ("Manufacturer","Manufacturer Part","Footprint","Value"))
        require(row["Supplier"]=="LCSC" and re.fullmatch(r"C\d+",supplier)
                and all(meta[:3]) and stock.setdefault(supplier,meta)==meta,"conflicting stock")
        for ref in refs:
            require(ref not in catalog,"duplicate reference")
            catalog[ref]=dict(maker=meta[0],mpn=meta[1],package=meta[2],
                              value=meta[3],stock=supplier)
    return catalog


def one(rows,ref):
    found=[x for x in rows if x.get("designator")==ref]
    require(len(found)==1,"ambiguous designator")
    return found[0]


def scan(state,catalog):
    complete={x.get("designator") for x in state["attrs"]}
    require(complete==set(catalog) and len(complete)==len(state["attrs"]),"revision conflict")
    ops=[]
    matched=0
    for ref,item in sorted(catalog.items()):
        if not re.fullmatch("[RC][0-9]+",ref):
            continue
        sch=one(state["sch"]["components"],ref)
        layout=one(state["attrs"],ref)
        board=one(state["pcb"]["components"],ref)
        rows=[x for x in state["sch"]["netlist"]["rows"] if x["designator"]==ref]
        require(item["mpn"]==sch["componentName"]==sch["symbolName"] and
                item["package"]==layout["footprint"]["name"]==sch["footprint"],
                "order code or package conflict")
        require(sch["uniqueId"] and sch["uniqueId"]==layout["uniqueId"]
                and len(rows)==2 and all(x["uniqueId"]==sch["uniqueId"] for x in rows),
                "ambiguous binding")
        nets={str(x["pinNumber"]):x["net"] for x in rows}
        require(len(board["pads"])==2 and set(nets)=={"1","2"} and all(nets.values())
                and {str(p["padNumber"]):p["net"] for p in board["pads"]}==nets,
                "pad mismatch")
        recorded=sch["value"]
        target=item["value"]
        require(recorded and recorded==layout["value"]==sch["otherProperty"]["Value"]
                and all(x["value"]==recorded for x in rows),"not a synchronous value")
        require(re.fullmatch(r"[0-9.]+[kM]?Ω" if ref.startswith("R") else r"[0-9.]+[unp]F",
                             target),"unsupported nominal")
        matched+=1
        if recorded!=target:
            ops.append(dict(ref=ref,old=recorded,new=target))
    return dict(devices=len(catalog),covered=matched,ops=ops)


if __name__=="__main__":
    inp=json.load(sys.stdin)
    print(json.dumps(scan(inp["state"],parts(bytes.fromhex(inp["list"])))))
