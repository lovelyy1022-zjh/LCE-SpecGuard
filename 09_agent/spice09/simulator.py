"""Restricted numerical fixtures. No project text or model cards enter the simulator."""
import functools
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent


def check(ok,why):
    if not ok:
        raise ValueError(why)


def pack(x):
    return (json.dumps(x,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+"\n").encode()


def read(path):
    return json.loads(path.read_bytes())


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def save(path,data):
    with path.open("xb") as f:
        f.write(pack(data))


def version():
    text=subprocess.check_output(["ngspice","-v"],text=True,timeout=10)
    return re.search(r"ngspice-[\d.]+",text)[0]


@functools.lru_cache(maxsize=4096)
def simulate(vdd,r,c,gate=True,populated=True,reverse=False,bridge=False,diode=False):
    for x,lo,hi in [(vdd,1.5,6),(r,.001,1e10),(c,1e-14,.01)]:
        check(type(x) in (float,int) and lo<=x<=hi,"fixture range")
    # Open-drain node. Gate pulse turns the MOSFET on at 4 us.
    # The optional clamp is normally reverse-biased.
    net=["Open drain transient","Vdd rail 0 "+str(vdd),f"Rload rail out {r}",
         f"Cload out 0 {c}","Rleak out 0 100meg",
         ".model sw NMOS(level=1 VTO=0.9 KP=0.08 Lambda=0.02)",
         ".model cl D(Is=1e-12 N=1.2 Rs=.1)",
         "Vg gate 0 PULSE(0 "+str(vdd if gate else 0)+" 4u 5n 5n 5u 20u)"]
    if populated:
        net.append("M1 out gate 0 0 sw L=1u W=10u")
    if diode:
        net.append("Dcl out 0 cl" if reverse else "Dcl 0 out cl")
    if bridge:
        net.append("Rbridge out 0 0.2")
    net.extend([".tran 20n 16u",".meas tran high FIND v(out) AT=3u",
                ".meas tran low FIND v(out) AT=8u",".meas tran recover FIND v(out) AT=14u",
                ".meas tran supply FIND i(Vdd) AT=8u",".end"])
    return run_deck(net,["high","low","recover","supply"])


def run_deck(lines,keys):
    raw=("\n".join(lines)+"\n").encode("ascii")
    with tempfile.TemporaryDirectory() as folder:
        f=Path(folder)/"test.cir"
        f.write_bytes(raw)
        proc=subprocess.run(["ngspice","-n","-b",f.name],cwd=folder,capture_output=True,timeout=15)
    text=(proc.stdout+proc.stderr).decode("ascii","replace")
    check(proc.returncode==0 and not re.search("aborted|failed!|fatal|timestep too small|singular matrix",text,re.I),
          "simulation failed "+text[-300:])
    out={"deck":digest(raw)}
    for key in keys:
        match=re.search(r"^"+key+r"\s*=\s*([+0-9e.E-]+)",text,re.M)
        check(match and math.isfinite(float(match[1])),"missing "+key+" "+text[-280:])
        out[key]=float(match[1])
    return out


@functools.lru_cache(maxsize=128)
def translate(r1,r2):
    for v in (r1,r2):
        check(type(v) in (int,float) and .001<=v<=1e10,"rail resistance")
    # Two real pull networks, generic NMOS, nominal 3.3 V and 5 V bench rails.
    return run_deck(["Pass switch","Vlo lv 0 3.3","Vhi hv 0 5",f"Rlo lv source {r1}",
        f"Rhi hv drain {r2}","Clo source 0 80p","Chi drain 0 80p",
        "Mpass drain lv source source sw L=1u W=10u","Mdrive source gate 0 0 sw L=1u W=10u",
        ".model sw NMOS(level=1 VTO=.9 KP=.08 Lambda=.02)",
        "Vg gate 0 PULSE(0 3.3 4u 5n 5n 5u 20u)",".tran 20n 16u",
        ".meas tran high FIND v(drain) AT=3u",".meas tran low FIND v(drain) AT=8u",
        ".meas tran recover FIND v(drain) AT=14u",".end"],["high","low","recover"])


@functools.lru_cache(maxsize=512)
def bypass(c):
    check(type(c) in (float,int) and 1e-14<=c<=.01,"capacitance")
    return run_deck(["Charge removal","Itest 0 out PULSE(0 1m 1u 1n 1n 1u 10u)",
            f"Cstore out 0 {c}","Rleak out 0 1meg",".tran 10n 3u",
            ".meas tran step FIND v(out) AT=2.01u",".end"],["step"])


def ok(result,v):
    return (result["high"]>=.85*v and result["low"]<=.15*v and
            result["recover"]>=.7*v and abs(result["supply"])<=.012)
