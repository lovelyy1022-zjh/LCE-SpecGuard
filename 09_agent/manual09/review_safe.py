"""Deployment boundary. Model-only interpretations stay outside the electrical verdict."""
import argparse
from copy import deepcopy
from pathlib import Path

from manual import (Local, Replay, joint, link, proto, read, require, review, report, save,
                    verify_originals)
from catalog09 import DOCS, TIMER


def separate(run):
    """Never overwrite a measured record. Keep uncorroborated role guesses as notes."""
    data=deepcopy(run)
    data.update(version="09.manual.2",measuredProtocol=run["version"])
    for row in data["items"]:
        if row.get("source")=="model":
            row["modelSuggestion"]=row["final"]
            row.update(source="pending",reason="needs-independent-direction",final=link([],None))
    for timer in data["timers"]:
        # The conditions describe assumed node states, not measured waveforms.
        require(timer["revision"]==DOCS[TIMER]["revision"] and timer["page"]==3,"timer revision")
        timer["fromTable"]={"below_half_CONT":"高","above_CONT":"低"}[timer["condition"]]
        timer["agreement"]=None if timer["prediction"] is None else timer["prediction"]==timer["fromTable"]
    return data


def render(data):
    text=report(data)
    lines=["","## 人工核对","", "未由器件规格或明确接口支持的模型方向只作线索。"]
    for row in data["items"]:
        if row.get("reason")=="needs-independent-direction":
            lines.append(f"- {row['net']} 模型建议的驱动脚 {row['modelSuggestion']['driver']} 未经确认，未发出警报。")
        if row.get("electrical",{}).get("reason"):
            lines.append(f"- {row['net']} 证据缺口 {row['electrical']['reason']}。")
    for timer in data["timers"]:
        label={True:"一致",False:"冲突，保留手册结论",None:"未调用"}[timer["agreement"]]
        lines.append(f"- {timer['at']} 假设 {timer['condition']}，手册推导 OUT {timer['fromTable']}，"
                     f"模型核对 {label}。该项没有采集实际波形。")
    if data["failures"]:
        lines.append(f"- 存在 {len(data['failures'])} 次流程异常，请核对 review.json。")
    return text+"\n".join(lines)+"\n"


def main():
    p=argparse.ArgumentParser(description="只读手册审查，模型建议须独立佐证")
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--originals",type=Path)
    group=p.add_mutually_exclusive_group()
    group.add_argument("--local",action="store_true")
    group.add_argument("--replay",type=Path)
    args=p.parse_args()
    if args.originals:
        verify_originals(args.originals)
    raw=args.input.read_bytes()
    joint.inspect_snapshot(raw)
    args.out.mkdir(parents=True,exist_ok=False)
    client=Local(args.out) if args.local else Replay(args.replay) if args.replay else None
    run=review(raw,client)
    data=separate(run)
    if args.replay:
        require(not client.invalid and not client.records,"transport mismatch")
        prior=read(args.replay/"review.json")
        historical=prior["version"]==run["version"]
        proto.guard(run if historical else data,prior)
        expected=report(run) if historical else render(data)
        require(expected.encode()==(args.replay/"report.md").read_bytes(),"report mismatch")
    save(args.out/"review.json",data)
    with (args.out/"report.md").open("x",encoding="utf8",newline="\n") as fp:
        fp.write(render(data))
    print(args.out/"report.md")
    return 0 if data["finalized"] else 1


if __name__=="__main__":
    raise SystemExit(main())
