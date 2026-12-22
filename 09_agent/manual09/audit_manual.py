"""Local independent association audit and reverse-order replay. Never publish raw records."""
import json
from pathlib import Path
import sys

from stats_manual import read,sha,validate,check,ROOT,FAULTS
from manual import role_request,resolve,ROLES,report,review,Replay,proto
from trial_manual import manifest,REAL,private_inputs


def audit(store):
    result=read(store/"paired.json")
    validate(result)
    check(sha(store/"seal.json")==result["seal"],"seal drift")
    seal=read(store/"seal.json")
    out=store/"measured"
    check(seal["freeze"]==result["freeze"] and manifest(out)==seal["files"],"archive")
    check(private_inputs(store)==read(store/"copies.json"),"engineering copy drift")
    keys=read(ROOT/"key.json")
    lines=["# 同组逐项对照","","信号网显示驱动脚及判定。待查、弃答和位置错误均计错。",""]
    reversed_count=0
    total=0
    for name,labels in keys.items():
        base=out/name
        runs={a:read(base/a/"review.json") for a in ("guarded","manual")}
        raw=(ROOT/"boards"/(name+".json")).read_bytes()
        nets=sorted(x["net"] for x in json.loads(raw)["nets"])
        client=Replay(base/"manual")
        wire={r["label"]:r for r in client.records}
        swapped=json.loads(raw)
        swapped["components"].reverse()
        for net in swapped["nets"]:
            net["pins"].reverse()
        replay=review(json.dumps(swapped).encode(),client)
        check(not client.records and not client.invalid,"reordered snapshot mismatch")
        proto.guard(replay["items"],runs["manual"]["items"])
        lines.extend([f"## {name} · [换序版](private/measured/{name}/guarded/report.md) · "
            f"[新版](private/measured/{name}/manual/report.md)","",
            "|网络|预期|换序版|新版|依据|新版正确|","|---|---|---|---|---|---|"])
        for i,x in enumerate(labels):
            expected=result["boards"][name]["items"][i]
            for arm,r in runs.items():
                t,=[t for t in r["items"] if t["net"]==x["net"]]
                f=t["final"]
                ok=f["verdict"]==x["verdict"]
                if x["task"]=="signal":
                    ok=ok and f["driver"]==x["driver"] and set(x["receivers"])==set(f["receivers"])
                    ok=ok and set(x["exposed"])==set(f["exposed"])
                else:
                    ok=ok and f["at"] in x["allowed"] and (x["task"]!="bus" or f["count"]==x["count"])
                check(expected[arm]["correct"]==ok and expected[arm]["alert"]==(f["verdict"] in FAULTS),
                      "score mismatch")
                if arm=="guarded":
                    old=f
                if arm=="manual" and x["family"]=="function":
                    rebuilt={}
                    for idx,dev in reversed(list(enumerate(t["devices"],1))):
                        rec=wire[f"N{nets.index(x['net'])+1}_pin{idx}"]
                        proto.guard(rec["request"],role_request(x["net"],dev))
                        payload=json.loads(rec["request"]["messages"][1]["content"])
                        check(payload==dict(net=x["net"],pin=dev["pin"]),"candidate leakage")
                        answer=json.loads(json.loads(rec["raw"])["message"]["content"])
                        rebuilt[dev["at"]]=ROLES[answer["role"]]
                    check(t["roles"]==rebuilt and resolve(t["devices"][::-1],rebuilt)==t["final"],"order drift")
                    reversed_count+=1
            def show(d):
                return str(d.get("driver") or d.get("at") or "—")+" "+d["verdict"]
            lines.append(f"|{x['net']}|{show(x)}|{show(old)}|{show(f)}|{t['source']}|{'是' if ok else '否'}|")
            total+=1
        lines.append("")
    lines+=["## 真实工程副本单列",""]
    for k in REAL:
        lines.append(f"- [{k}](private/measured/{k}/manual/report.md)")
    print("checked",total,"comparisons and",reversed_count,"reversed role assignments")
    return "\n".join(lines)+"\n"


if __name__=="__main__":
    store=Path(sys.argv[1])
    text=audit(store)
    if "--detail" in sys.argv[2:]:
        with (store.parent/"逐项对照.md").open("x",encoding="utf8",newline="\n") as f:
            f.write(text)
