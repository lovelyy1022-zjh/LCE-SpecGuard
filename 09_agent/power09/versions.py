"""Release files are bound to immutable revision, project and digest before parsing."""
from pathlib import Path
import hashlib
from io import BytesIO,StringIO
import csv
import re


def require(ok,reason):
    if not ok:
        raise ValueError(reason)


def checked(path,release,project,revision):
    require(project and revision and (project,revision)==(release["project"],release["revision"]),"wrong release")
    data=Path(path).read_bytes()
    require(hashlib.sha256(data).hexdigest()==release["sha256"],"file changed")
    return data


def bom(path,release,project,revision):
    data=checked(path,release,project,revision)
    if Path(path).suffix.lower()==".xlsx":
        import openpyxl
        book=openpyxl.load_workbook(BytesIO(data),read_only=True,data_only=True)
        require(len(book.worksheets)==1,"ambiguous worksheets")
        rows=list(book.active.values)
        book.close()
    else:
        rows=list(csv.reader(StringIO(data.decode("utf-8-sig"))))
    fields=rows[0]
    require(len(set(fields))==len(fields),"duplicate field")
    records={}
    for row in rows[1:]:
        x=dict(zip(fields,row))
        if not any(row):
            continue
        if not x.get("Designator") and not x.get("Manufacturer Part") and not x.get("Footprint"):
            continue
        refs=[k.strip() for k in str(x["Designator"]).split(",")]
        require(len(refs)==int(x["Quantity"]),"quantity mismatch")
        for r in refs:
            require(re.fullmatch(r"[A-Za-z][A-Za-z0-9_.$-]*",r) and r not in records,"invalid designator")
            require(x["Footprint"] and (x.get("Value") or x.get("Manufacturer Part")),"incomplete line")
            records[r]=dict(value=x.get("Value") or "",package=x["Footprint"],
                            part=x.get("Manufacturer Part"),sku=x.get("Supplier Part"))
    require(records,"empty BOM")
    return records
