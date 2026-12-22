"""Scoped 5 V SPICE benches and optional time-aligned oscilloscope comparisons."""
import argparse
import bisect
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import zipfile

LIBS={
    "SBVM783":("TPS7A0533P_TRANS.lib","4b25287eaf7513a44569a1db396d30de99ba5e70ab14a7448c3c792776677d40",
               "X1 vin 0 vin out 0 TPS7A0533P_TRANS",3.3),
    "SNOM483":("LM1117_N_1P8_TRANS.LIB","a2f32f87d869d3432e90685b57ed7ff994347e8f48cc42e1586ec774c921347d",
               "X1 vin out 0 0 LM1117_N_1P8_TRANS",1.8),
    "SBOMAM9":("lmv358a.lib","a4f1ab887577687071a82e99ec73d2d6737a57953d635be0a190e49d7ba59f06",
               "X1 ref out vin 0 out LMV358A",1.2),
    "SNOM268":("lmx58_lm2904.lib","467a3e573420d1f5a21fab57b76be0e13073e854f609a73459a191958e314726",
               "X1 ref out vin 0 out LMX58_LM2904",1.2)}
LDO=("SBVM783","SNOM483")
TIMES=[.0018]+[.002+t*1e-6 for t in (1,2,4,8,12,20,50,100,200,350,401,405,415,480,600)]


def card(folder,k):
    name,sha,_,_=LIBS[k]
    with zipfile.ZipFile(folder/(k+".zip")) as z:
        if z.getinfo(name).file_size>100000:
            raise ValueError("large card")
        raw=z.read(name)
    if hashlib.sha256(raw).hexdigest()!=sha:
        raise ValueError("unverified model")
    return raw


def fetch(folder):
    folder.mkdir()
    for k in LIBS:
        subprocess.run(["curl","--fail","--location","--proto","=https","--max-filesize","1000000",
                        "--max-time","60","-o",str(folder/(k+".zip")),"https://www.ti.com/lit/zip/"+k],check=True)
        card(folder,k)


def fixture(folder,key,ma=20):
    if type(ma)!=int or not 1<=ma<=100:
        raise ValueError("current")
    lines=["Transient bench",".inc device.lib","V1 vin 0 5",LIBS[key][2]]
    if key in LDO:
        lines.extend(["C1 out 0 10u","R1 out 0 1k",f"I1 out 0 pulse(0 {ma}m 2m 1u 1u .4m 5m)"])
    else:
        lines.extend(["Vref ref 0 pulse(1.2 1.5 2m 1u 1u .4m 5m)","R1 out 0 10k"])
    lines.extend([".tran 1u 3m",".meas tran low min v(out) from=2m to=2.4m"])
    lines.extend(f".meas tran v{i} find v(out) at={t:.10f}" for i,t in enumerate(TIMES))
    with tempfile.TemporaryDirectory() as d:
        tmp=Path(d)
        (tmp/"device.lib").write_bytes(card(folder,key))
        (tmp/".spiceinit").write_text("set ngbehavior=ps\n")
        (tmp/"test.cir").write_text("\n".join(lines+[".end",""]))
        out=subprocess.run(["ngspice","-b","test.cir"],cwd=tmp,capture_output=True,timeout=40,check=True)
    text=(out.stdout+out.stderr).decode("ascii","replace")
    if re.search("aborted|failed!|fatal|timestep too small",text,re.I):
        raise RuntimeError("unreliable transient")
    def val(label):
        match=re.search("^"+label+r"\s*=\s*([0-9.Ee+-]+)",text,re.M)
        if not match or not math.isfinite(float(match[1])):
            raise ValueError("missing sample")
        return float(match[1])
    return [val("v"+str(i)) for i in range(len(TIMES))],val("low")


def scope_values(path):
    # SI units. Trigger at 2 ms. Refuse extrapolation and very sparse traces.
    with path.open(encoding="utf-8-sig",newline="") as stream:
        rows=[(float(x["time_s"]),float(x["voltage_V"])) for x in csv.DictReader(stream)]
    if len(rows)<2 or not all(math.isfinite(t) and math.isfinite(v) for t,v in rows):
        raise ValueError("invalid trace")
    if any(t>=u for (t,_),(u,_) in zip(rows,rows[1:])):
        raise ValueError("time order")
    t,v=zip(*rows)
    values=[]
    for at in TIMES:
        i=bisect.bisect_left(t,at)
        if i<len(t) and abs(t[i]-at)<1e-12:
            values.append(v[i])
        elif not i or i==len(t) or t[i]-t[i-1]>1.01e-6:
            raise ValueError("sample gap")
        else:
            values.append(v[i-1]+(v[i]-v[i-1])*(at-t[i-1])/(t[i]-t[i-1]))
    return values


def match(measured,grid):
    def rmse(row):
        return 1000*math.sqrt(sum((x-y)**2 for x,y in zip(row,measured,strict=True))/len(row))
    scores=sorted((rmse(v),ma) for ma,v in grid.items())
    err,best=scores[0]
    return dict(nearestmA=best,rmsemV=round(err,5),marginmV=round(scores[1][0]-err,5),
                resolved=err<=2 and scores[1][0]-err>.1)


def run(folder,scope=None,key=None):
    results={}
    for k,(_,_,_,nominal) in LIBS.items():
        if key and key!=k:
            continue
        y,low=fixture(folder,k)
        if abs(y[0]-nominal)>.03 or (k not in LDO and abs(y[9]-1.5)>.03):
            raise ValueError("operating point")
        data=dict(preV=y[0],minimumV=low,lateV=y[9],recoveredV=y[-1])
        if k in LDO:
            grid={a:y if a==20 else fixture(folder,k,a)[0] for a in (10,20,30,40)}
            if scope:
                data["scope"]=match(scope_values(scope),grid)
            else:
                # Off-grid synthetic check. Do not claim this as a hardware observation.
                test=fixture(folder,k,27)[0]
                data["synthetic27mA"]=match([round(v,4) for v in test],grid)
        results[k]=data
    return results


if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("--fetch",action="store_true")
    p.add_argument("--scope",type=Path)
    p.add_argument("--model",choices=LDO)
    a=p.parse_args()
    if a.scope and not a.model:
        p.error("--scope requires --model")
    if a.fetch:
        fetch(a.folder)
    print(json.dumps(run(a.folder,a.scope,a.model),indent=2))
