"""Additional identified sources, with separate levels for file and online verification."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "manual09"))
from manual import review, require, read, save, TIMER, verify_originals
from catalog09 import identity, INVERTER, DOCS
from batch import sha, canonical, manifest, signature
from fixtures_steps import encode, shape

BME = "BME280"
TP = "TP4056-42-EMSOP8"
AHC = "SN74AHC04DR"
HCT = "SN74HCT04DR"
AMP = "LMV321IDBVR"
MCU = "STM32F103C8T6"
TI = "https://www.ti.com/lit/ds/symlink/"
EXTRA = {
    BME: dict(file="bme280", revision="BST-BME280-DS001-24 (cover)", pages=[2,32,33,38,39],
              package="LGA-8", io=[1.2,3.6], vdd=[1.71,3.6],
              url="https://www.bosch-sensortec.com/media/boschsensortec/downloads/datasheets/bst-bme280-ds002.pdf",
              fact="CSB接VDDIO选择I2C。SDO接地时七位地址0x76，接VDDIO时0x77。",
              sha256="a2ccdb449fec94380742fe8eec851a11d9bd4142252d332b34682b4deecd7d89"),
    TP: dict(file="tp4056", revision="2.3", pages=[3,6], package="MSOP-8",
             url="https://www.toppwr.com/uploadfile/file/20240125/65b1c5246d0a0.pdf",
             fact="CE高电平允许工作，低电平禁止充电。只判断使能，不判断是否正在充电。",
             sha256="3d3c34dc1e906e37d54a4c1ff38637b5eb1c40840b4d276b3d636655538940fe"),
    AMP: dict(file="lmv321", revision="SLOS263Y", pages=[3,5], package="SOT-23-5",
              url=TI+"lmv321.pdf", supply=[2.7,5.5],
              sha256="f8db3d387ace5fe62c43ff3dc0e375aab81661db2d4e525aa16d3431fcb1c26c"),
    AHC: dict(file="sn74ahc04", revision="SCLS231P", pages=[1,3,4], package="SOIC-14",
              url=TI+"sn74ahc04.pdf", supply=[2,5.5], inputLimit=5.5,
              fact="每一级反相器Y输出与对应A输入逻辑相反。",
              sha256="da1e18e887be71dfe3b2f69341cd7ab969b75a7a1929aec4346fdc32e2c24962"),
    HCT: dict(file="sn74hct04", revision="SCLS042F", pages=[1,3,4], package="SOIC-14",
              url=TI+"sn74hct04.pdf", supply=[4.5,5.5], inputLimit="VCC",
              sha256="75bcfed061ffcf32d8fb46b04d59b35f7ee6c1c73a6314bd11161795fd4fbc1b"),
    MCU: dict(revision="DS5319 Rev 20", pages=[29,32,37], package="LQFP-48",
              url="https://www.st.com/resource/en/datasheet/stm32f103c8.pdf",
              ft={"14":False, "42":True, "43":True}, nonFtAbsoluteMax=4.0, verification="online"),
}
ROLES = {BME:"GND CSB SDI SCK SDO VDDIO GND VDD".split(),
         TP:"TEMP PROG GND VCC BAT STDBY# CHRG# CE".split(),
         AHC:list(INVERTER.values()), HCT:list(INVERTER.values())}
VOLTS = {"3V3":3.3, "5V":5, "VBUS":5, "GND":0}


def documents(folder):
    verified = verify_originals(folder)
    for name, doc in EXTRA.items():
        if "sha256" in doc:
            digest = sha(folder/(doc["file"]+".pdf"))
            require(digest == doc["sha256"], "manual drift " + name)
            verified[name] = digest
    return verified


def identify(part):
    name = part["name"]
    if name not in EXTRA:
        return identity(part)
    doc = EXTRA[name]
    if (part.get("footprint") or "").split("_")[0] != doc["package"]:
        return None
    pins = {str(p["pinNumber"]):p["pinName"] for p in part["pins"]}
    if len(pins) != len(part["pins"]):
        return None
    if name in ROLES:
        target = {str(i):r for i,r in enumerate(ROLES[name],1)}
        if name == TP and pins.get("9") == "9":
            target["9"] = "9"
        if pins != target:
            return None
    elif name == MCU:
        if len(pins)!=48 or any(pins.get(k,"").split("/")[0]!=r
                               for k,r in {"14":"PA4","42":"PB6","43":"PB7"}.items()):
            return None
    elif name == AMP and (len(pins)!=5 or pins.get("5")!="V+" or pins.get("2")!="V-"):
        return None
    return name


def limit(name, field, volts, supply=None):
    spec = EXTRA[name][field]
    if field == "inputLimit":
        spec = [0, supply if spec == "VCC" else spec]
    if volts is None or spec[1] is None:
        return "pending"
    return "pass" if spec[0] <= volts <= spec[1] else "outside"
