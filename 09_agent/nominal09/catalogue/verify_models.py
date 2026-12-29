"""Rebuild the public data from retained manufacturer pages. No supplier documents required."""
import argparse
from hashlib import sha256
from urllib.request import urlopen
import html
import json
from pathlib import Path
import re


def extract(url, blob):
    key = url.split("/")[-1].split(".")[0]
    text = blob.decode("utf8")
    clean = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text)))
    if key.startswith(("ERA","ERJ")):
        if not (key + " :" in clean or key + " - " in clean):
            return {}
        m = re.search(r"Power Rating \(W\) ([.\d]+) Chip Size [^:]+:([0-9]{4})\) Resistance Values \(.\) ([.\d]+) Resistance Tolerance \(%\) ([.\d]+)", clean)
        if not m:
            return {}
        row = dict(vendor="PANASONIC", kind="R", case=m[2], q=float(m[3]),
                   voltage=None, watts=float(m[1]), tolerance=float(m[4]), url=url)
        return {key: row}
    if key.startswith("CL"):
        if key + "#" not in clean:
            return {}
        size = re.search(r"Size Code (\d{4}) ", clean)
        m = re.search(r"Capacitance ([.\d]+)\s*([pnuµμ])F Tolerance ±([.\d]+)% Rated Voltage ([.\d]+)Vdc", clean)
        ids = sorted(set(re.findall(r"<li>\s*(" + key + r"[A-Z])\s*</li>",text)))
        if not (m and size and ids and "Status Mass Production" in clean):
            return {}
        factor = {"p":1,"n":1000,"u":1000000,"µ":1000000,"μ":1000000}[m[2]]
        return {code: dict(vendor="SAMSUNG", kind="C", case=size[1], q=float(m[1])*factor,
                           voltage=float(m[4]), tolerance=float(m[3]), url=url)
                for code in ids}
    return {}


def verify(cache,fetch=False):
    import fitted
    fitted.catalog()
    manifest = json.loads((fitted.HERE / "models.json").read_bytes())
    urls = sorted({row["url"] for row in manifest.values() if row["vendor"] != "TDK"})
    checked = {}
    markers = {}
    cache.mkdir(exist_ok=True,parents=True)
    for url in urls:
        if not url.startswith(("https://industrial.panasonic.com/ww/products/pt/",
                               "https://product.samsungsem.com/mlcc/")):
            raise ValueError("unexpected product site")
        name = url.split("/")[-1].split(".")[0]
        p = cache/name
        if fetch and not p.exists():
            with urlopen(url,timeout=20) as stream:
                raw = stream.read(1500000)
            if not extract(url,raw):
                raise ValueError("unrecognized product page "+url)
            with p.open("xb") as f:
                f.write(raw)
        raw = p.read_bytes()
        entries = extract(url,raw)
        expected = {code:item for code,item in manifest.items() if item["url"] == url}
        if not expected or entries!=expected:
            raise ValueError("verify manufacturer page "+url)
        markers[name] = sha256(raw).hexdigest()
        checked.update(entries)
    if len(checked) != len(manifest)-2:
        raise ValueError("coverage mismatch")
    return markers


def legacy(archive):
    import fitted
    count=0
    models=json.loads((fitted.HERE/"models.json").read_bytes())
    for code, row in fitted.prev.catalog().items():
        if code in models or row[0]!="PANASONIC":
            continue
        raw=(archive/(code+".html")).read_text("utf8")
        page=re.sub(r"\s+"," ",html.unescape(re.sub(r"<[^>]+>"," ",raw)))
        m=re.search(r"Chip Size [^:]+:([0-9]{4})\) Resistance Values \(.\) ([.\d]+)",page)
        if not (code in page and m and (m[1],float(m[2]))==row[2:4]):
            raise ValueError(code)
        count+=1
    return count


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache",type=Path)
    p.add_argument("--fetch",action="store_true")
    p.add_argument("--old-archive",type=Path)
    args=p.parse_args()
    records=verify(args.cache,args.fetch)
    print("accepted manufacturer pages",len(records))
    if args.old_archive:
        print("archived model pages",legacy(args.old_archive))
