"""Local, exact-MPN evidence. Only reviewed, digest-pinned Samsung HTML is admissible."""
from hashlib import sha256
from pathlib import Path
import re

from bs4 import BeautifulSoup

HERE = Path(__file__).resolve().parent
PRIVATE = HERE / "private"
FH = "0603X106K6R3NT"
SAMSUNG = {
    "CL10A106KP8NNNC": ("samsung.html", "9a4aa6e4eed3b1acdcda8d8f6f0baaa1f2b6f76f618ca8dbd5df89f8b714ed15", "10.0", "±10%"),
    "CL10A106MQ8NNNC": ("samsung_low.html", "0685c45d75699cb339bb6fc9f32890bbac7f9103544e3c297cd4da2e49b4f06a", "6.3", "±20%"),
}
FAMILY = ("fh.pdf", "705023d3be0454148a96fc2715d249a32d8ff442e70b64d1116d3490ed1d8136")
FAMILY_URL = "https://atta.szlcsc.com/upload/public/pdf/source/20260730/02F3503A6D76391150EDFB346112EFA5.pdf"


def extract(raw, part, volts, tolerance):
    page = BeautifulSoup(raw, "html.parser")
    if (not page.title or page.title.get_text(strip=True) !=
            part[:-1] + "# | MLCC | SAMSUNG ELECTRO-MECHANICS" or
            not any(li.get_text(strip=True) == part for li in page.select("li"))):
        raise ValueError("unbound package")
    tables = []
    for table in page.select("table"):
        rows = [[td.get_text(strip=True) for td in tr.select("th, td")] for tr in table.select("tr")]
        if any(row and row[0] == "Rated Voltage" for row in rows):
            tables.append(rows)
    rows, = tables
    for k, v in (("Rated Voltage", volts + "Vdc"), ("Tolerance", tolerance),
                 ("Temperature Characteristic", "X5R(-55 ~ +85)"), ("Capacitance", "10.0uF")):
        if [r for r in rows if r and r[0] == k] != [[k, v]]:
            raise ValueError("conflicting characteristics")
    if not any("0603 (1608)" in tr.get_text() for tr in page.select("tr")):
        raise ValueError("size not verified")
    return float(next(r[1][:-3] for r in rows if r and r[0] == "Rated Voltage"))


class Manufacturer:
    kind = "real"

    def __init__(self, root=PRIVATE):
        self.root = root

    def lookup(self, comp):
        from lce_specguard09.spec_store import identity_of_component
        ident = identity_of_component(comp)
        part = ident["manufacturerPart"]
        record = dict(identity=ident, kind=self.kind, valueV=None, source=None,
                      manufacturerVerified=False, status="miss")
        if not isinstance(part, str) or not part.strip():
            return dict(record, status="identity-incomplete")
        if part not in SAMSUNG and part != FH:
            return record
        props = comp.get("otherProperty") or {}
        for obj in (props, comp):
            for key in ("Manufacturer Part", "manufacturerPart", "componentName", "name"):
                if obj.get(key) and obj[key] != part:
                    return dict(record, status="conflict")
            for key in ("Manufacturer", "manufacturer"):
                maker = str(obj.get(key) or "").strip().upper()
                allowed = {"FH", "FENGHUA"} if part == FH else {"SAMSUNG", "SAMSUNG ELECTRO-MECHANICS", "SAMSUNG ELECTRO-MECHANICS CO., LTD."}
                if maker and maker not in allowed:
                    return dict(record, status="conflict")
            for key in ("Supplier Part", "lcsc", "LCSC Part"):
                if obj.get(key) and obj[key] != {FH: "C99231", "CL10A106KP8NNNC": "C19702"}.get(part):
                    return dict(record, status="conflict")
        if comp.get("footprint") and comp["footprint"] not in ("C0603", "0603"):
            return dict(record, status="conflict")
        if comp.get("value") and not re.fullmatch(r"10(?:\.0+)?\s*[uµμ]F", str(comp["value"]), re.I):
            return dict(record, status="conflict")
        if part == FH:
            file, digest = FAMILY
            source = dict(manufacturer="FENGHUA", documentId="General Type MLCC",
                          revision="A0005 (history row, cover undated)", page="PDF 10 / printed 8",
                          table="0603 X5R 10uF: multiple voltage columns", url=FAMILY_URL,
                          sha256=digest, exactPartListed=False)
        else:
            file, digest, volts, tolerance = SAMSUNG[part]
            source = dict(manufacturer="Samsung Electro-Mechanics", documentId=part[:-1]+"#",
                          revision="captured 2026-12-17, no revision printed", page="HTML",
                          table="List of part numbers with package codes / Characteristics / Rated Voltage",
                          parameter="Rated Voltage", unit="Vdc", manufacturerPart=part,
                          conditions=f"0603 X5R -55 to +85 C, 10.0uF {tolerance}",
                          url="https://product.samsungsem.com/mlcc/"+part[:-1]+".do", sha256=digest)
        record["source"] = source
        try:
            raw = (self.root / file).read_bytes()
        except OSError:
            return dict(record, status="unavailable")
        if sha256(raw).hexdigest() != digest:
            return dict(record, status="tampered")
        if part == FH:
            return dict(record, status="family-only")
        try:
            value = extract(raw, part, volts, tolerance)
        except ValueError:
            return dict(record, status="conflict")
        return dict(record, status="manufacturer", valueV=value, manufacturerVerified=True)
