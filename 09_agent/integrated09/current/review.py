"""User entry. Extended catalog is separate from the single frozen evaluation."""
import argparse
import json
import sys
from hashlib import sha256
from pathlib import Path
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent import Review, Local, require, write_run, save, unique_object, proto
from run import Replay, read, reconstruct
from filter_paths import inspect_snapshot
from materials import Manufacturer, PRIVATE, FH
from lce_specguard.evidence_gate import is_capacitor, parse_farads_uf

NANO = {
    "CL10B103KB8NNNC": (10,"a30bdd927886ab9475f853ac65cb5af5ea9c3ff381cd1e5b26095c5decaffdaf"),
    "CL10B104KB8NNNC": (100,"87a4125f7f31c4728ab56ec2008dd2c0b6eca190ea868824a1542b161d20a01b"),
}
WALSIN = "0603X226M100CT"


class Catalog(Manufacturer):
    def lookup(self, comp):
        result = super().lookup(comp)
        part = result["identity"]["manufacturerPart"]
        if not isinstance(part, str):
            return result
        if part == WALSIN:
            source = dict(documentId="ASC General Purpose 001AB AS",manufacturer="Walsin",
                page="4", table="General Electrical Data",revision="Dec 2016",
                url="https://atta.szlcsc.com/upload/public/pdf/source/20191217/C469650_84AD5C6F618CF4AC0C6D987F2E8FE6F8.pdf",
                sha256="e9efaa02d34ff794dd9cd393bfc59fd3e53be0821e10ea7f8e4e64a151e2630b", exactPartListed=False)
            try:
                good = sha256((self.root/"walsin2.pdf").read_bytes()).hexdigest()==source["sha256"]
                return dict(result,status="family-only" if good else "tampered",source=source)
            except OSError:
                return dict(result,status="unavailable",source=source)
        if part not in NANO:
            return result
        nf, expected = NANO[part]
        source = dict(documentId=part[:-1]+"#",manufacturerPart=part,
            manufacturer="Samsung Electro-Mechanics",page="HTML",revision="captured 2026-12-17",
            table="List of part numbers with package codes / Characteristics / Rated Voltage",
            parameter="Rated Voltage", unit="Vdc",conditions=f"0603 X7R -55 to +125 C, {nf} nF ±10%",
            sha256=expected,url=f"https://product.samsungsem.com/mlcc/{part[:-1]}.do")
        result["source"] = source
        for obj in (comp, comp.get("otherProperty") or {}):
            for k in ("Manufacturer Part","manufacturerPart","name","componentName"):
                if obj.get(k) and obj[k]!=part:
                    return dict(result,status="conflict")
            for k in ("Manufacturer","manufacturer"):
                if obj.get(k) and str(obj[k]).upper() not in ("SAMSUNG","SAMSUNG ELECTRO-MECHANICS"):
                    return dict(result,status="conflict")
            if any(obj.get(k) for k in ("Supplier Part","lcsc","LCSC Part")):
                return dict(result,status="identity-incomplete")
        if ((comp.get("value") and parse_farads_uf(comp["value"])!=nf/1000)
                or comp.get("footprint") not in (None,"0603","C0603")):
            return dict(result,status="conflict")
        try:
            raw = (self.root/(part[:-1]+".html")).read_bytes()
        except OSError:
            return dict(result,status="unavailable")
        if sha256(raw).hexdigest()!=expected:
            return dict(result,status="tampered")
        page = BeautifulSoup(raw,"html.parser")
        rows = [[td.get_text(strip=True) for td in tr.select("th,td")] for tr in page.select("tr")]
        fields = {"Rated Voltage":"50.0Vdc","Temperature Characteristic":"X7R(-55 ~ +125)",
                  "Tolerance":"±10%", "Capacitance":f"{nf}.0nF","Size Code":"0603 (1608)"}
        if (not any(x.get_text(strip=True)==part for x in page.select("li")) or
                not all([r for r in rows if r and r[0]==k]==[[k,v]] for k,v in fields.items())):
            return dict(result,status="conflict")
        return dict(result,status="manufacturer",manufacturerVerified=True,valueV=50.0)


def inventory(raw):
    screening = inspect_snapshot(raw)
    data = json.loads(raw, object_pairs_hook=unique_object)
    lib = Catalog()
    records = [lib.lookup(c) for c in data["components"] if is_capacitor(c)]
    return dict(inputSha256=screening["inputSha256"],filters=screening["paths"],
                components=records,executed=False,mode="catalog-only")


def report(inv):
    lines = ["# 电容原件核查", "", "只读查证，未运行模型。额定电压不表示该器件实际承受的电压。", "",
             "|位号|完整料号|厂家原件|额定电压|定位|","|---|---|---:|---:|---|"]
    for r in inv["components"]:
        q, src = r["identity"], r["source"] or {}
        v = str(r["valueV"])+" V" if r["manufacturerVerified"] else "待查"
        ref = f"[{src['manufacturer']}]({src['url']}) {src['page']}" if src else "无原件"
        lines.append(f"|{q['designator']}|{q['manufacturerPart']}|{r['status']}|{v}|{ref}|")
    lines += ["", "仅 manufacturer 可作为额定值依据。family-only 仅有系列表，miss 表示库内无可用原件。", "",
              "## 输入滤波规则核查", ""]
    for path in inv["filters"]:
        for load in path["loads"]:
            lines.append(f"- {path['net']} {load['at']} 回流 {load['returnNet']}，"
                         f"{load['state']}，匹配 {load['matched']}。")
    return "\n".join(lines)+"\n"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input",required=True,type=Path)
    p.add_argument("--out",required=True,type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--local",action="store_true",help="另行调用本机模型审查。默认仅做离线规格和滤波核查。")
    mode.add_argument("--replay",type=Path,help="从给定目录的本机响应回放，不调用模型。")
    a = p.parse_args()
    raw = a.input.read_bytes()
    if a.replay:
        saved = read(a.replay/"review.json")
        if "catalogVersion" in saved:
            client = Replay(a.replay)
            run = Review(raw,client,Catalog()).review()
            run["catalogVersion"] = "09.supplement.1"
            require(not client.records and not client.invalid,"未匹配的回放记录")
            proto.guard(run,saved)
        else:
            run = reconstruct(raw,a.replay)
        a.out.mkdir(parents=True,exist_ok=False)
        write_run(a.out,run)
        return 0 if run["finalized"] else 1
    inv = inventory(raw)
    a.out.mkdir(parents=True, exist_ok=False)
    save(a.out/"catalog.json",inv)
    with (a.out/"catalog.md").open("x",encoding="utf8") as f:
        f.write(report(inv))
    if a.local:
        run = Review(raw,Local(a.out),Catalog()).review()
        run["catalogVersion"] = "09.supplement.1"
        write_run(a.out,run)
        return 0 if run["finalized"] else 1
    return 0


if __name__=="__main__":
    raise SystemExit(main())
