"""Versioned, deliberately narrow data-sheet facts. Original PDFs remain local."""
import hashlib
from decimal import Decimal

HC="SN74HC04DR"
LVC="SN74LVC04ADR"
TIMER="TLC555IDR"
DOCS={
    HC:dict(file="sn74hc04",revision="SCLS078H",pages=[3,4,16],package="SOIC-14",
            supply=[2,6],inputLimit="VCC",
            sha256="e86dde2d0d4189820f270b3fb60085f1e5a1d654aad946953a9bcde30edae3fe"),
    LVC:dict(file="sn74lvc04a",revision="SCAS281T",pages=[4,5,15],package="SOIC-14",
             supply=[1.65,3.6],inputLimit=5.5,
             sha256="f53dfad545ee2ba72e4a7ed2af291d490c522b90a14e6a051424211aed366166"),
    TIMER:dict(file="tlc555",revision="SLFS043K",pages=[3,29],package="SOIC-8",
               sha256="b58f4f726409170d8e7bbe75c23da4f2f296ccb58b25fd818d3cd976bc038d49"),
}
INVERTER={1:"1A",2:"1Y",3:"2A",4:"2Y",5:"3A",6:"3Y",7:"GND",8:"4Y",9:"4A",
          10:"5Y",11:"5A",12:"6Y",13:"6A",14:"VCC"}
TIMER_PINS={1:"GND",2:"TRIG",3:"OUT",4:"RESET",5:"CONT",6:"THRES",7:"DISCH",8:"VDD"}


def verify_originals(folder):
    out={}
    for name,doc in DOCS.items():
        path=folder/(doc["file"]+".pdf")
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        if digest!=doc["sha256"]:
            raise ValueError("unverified document "+name)
        out[name]=digest
    return out


def identity(part):
    name=part.get("name")
    if name not in DOCS:
        return None
    package=part.get("footprint") or ""
    target=DOCS[name]["package"]
    if package!=target and not package.startswith(target+"_"):
        return None
    lookup=TIMER_PINS if name==TIMER else INVERTER
    pins={str(p["pinNumber"]):p for p in part["pins"]}
    if len(pins)!=len(part["pins"]) or any(
            lookup.get(i)!=pins.get(str(i),{}).get("pinName") for i in lookup) or len(pins)!=len(lookup):
        return None
    power,ground=(8,1) if name==TIMER else (14,7)
    if not pins[str(power)]["net"] or pins[str(ground)]["net"]!="GND":
        return None
    return name


def terminal(part,row):
    name=identity(part)
    if name not in (HC,LVC):
        return None
    doc=DOCS[name]
    at=row["at"]
    ref,num=at.split(".")
    pin=INVERTER.get(int(num)) if num.isdigit() else None
    lo,hi=doc["supply"]
    if (ref!=part["designator"] or not pin or pin!=row["pin"] or pin in ("VCC","GND") or
            not lo<=row["volts"]<=hi):
        return None
    limit=doc["inputLimit"]
    source=pin.endswith("Y")
    return dict(at=at,mpn=name,pin=pin,volts=row["volts"],role="out" if source else "in",
                limit=None if source else row["volts"] if limit=="VCC" else limit,
                revision=doc["revision"],pages=doc["pages"])


def compare(entries):
    drivers=[e for e in entries if e["role"]=="out"]
    loads=[e for e in entries if e["role"]=="in"]
    if len(drivers)!=1 or not loads or len(loads)+1!=len(entries):
        return None
    driver=drivers[0]
    exposed=[x["at"] for x in loads if Decimal(str(driver["volts"]))>Decimal(str(x["limit"]))]
    return dict(driver=driver["at"],receivers=[x["at"] for x in loads],exposed=exposed,
                verdict="high_to_low" if exposed else "no_high_to_low")
