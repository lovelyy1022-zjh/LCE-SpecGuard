"""Verify the paired indicators directly from local HTTP replies. Keep the drill-down local."""
import json
from pathlib import Path
import sys

from metrics_steps import HERE, ARMS, DEFECTS, read, sha, check, validate

CHOICES = {
    "bus":{"正常":"compliant:pullup_present", "异常":"bad_resistor", "缺失":"missing_pullup", "未知":"unknown"},
    "power":{"正常":"BYPASS_PRESENT", "缺失":"missing_decoupling", "未知":"evidence_missing"},
}


def extract(folder, label, arm, tag):
    answers = {}
    for f in sorted(folder.glob("[0-9][0-9][0-9]_*.json")):
        receipt = read(f)
        if receipt["request"] is None:
            continue
        data = json.loads(receipt["request"]["messages"][1]["content"])
        if data["net"] != label["net"]:
            continue
        name = receipt["label"]
        check(name.startswith(tag+"_") or name == tag, "wrong net binding")
        check(name not in answers, "duplicate call")
        answers[name] = json.loads(json.loads(receipt["raw"])["message"]["content"])
    if arm == "old":
        check(set(answers) in ({tag},{tag,tag+"_reanswer"}), "bad old sequence")
        return answers.get(tag+"_reanswer",answers[tag])
    check(set(answers)=={tag+"_"+s for s in ("anchor","count","decide")}, "bad step sequence")
    return dict(at=answers[tag+"_anchor"]["at"], count=answers[tag+"_count"]["count"],
                verdict=CHOICES[label["task"]][answers[tag+"_decide"]["result"]])


def audit(store, paired):
    check(sha(store/"seal.json") == paired["seal"], "seal drift")
    seal = read(store/"seal.json")
    check(seal["freeze"] == paired["freeze"], "freeze drift")
    dest = store/"measured"
    check({p.relative_to(dest).as_posix():sha(p) for p in dest.rglob("*") if p.is_file()}
          == seal["files"], "archive drift")
    keys = validate(paired)
    rows = []
    for name, labels in keys.items():
        board = read(HERE/"boards"/(name+".json"))
        nets = sorted(n["net"] for n in board["nets"])
        for i,x in enumerate(labels):
            tag = "N"+str(1+nets.index(x["net"]))
            facts = dict(board=name, expected=x)
            for arm in ARMS:
                folder = dest/name/arm
                reply = extract(folder,x,arm,tag)
                review = read(folder/"review.json")
                check(review["finalized"] and not review["executed"] and not review["proposals"], "run status")
                pin = reply["at"] in x["allowed"]
                count = reply["count"] == x["count"] if "count" in reply else None
                verdict = reply["verdict"] == x["verdict"]
                correct = pin and verdict and (x["task"]=="power" or count is True)
                confirmed = [f for f in review["findings"] if f["net"]==x["net"] and f["confirmed"]]
                detected = any(f["category"]==x["verdict"] and f["evidence"] in x["allowed"]
                               and f["evidence"]==reply["at"] for f in confirmed) and x["verdict"] in DEFECTS
                pending = any(r["net"]==x["net"] for r in review["pending"])
                expected = dict(pin=pin, count=count, verdict=verdict, correct=correct, detected=detected,
                                confirmed=bool(confirmed), pending=pending)
                check(expected == paired["boards"][name]["items"][i][arm], "wire score mismatch")
                facts[arm] = dict(**expected, reply=reply)
            rows.append(facts)
    return rows


def detail(rows):
    lines = ["# 上拉与去耦逐项对照", "",
             "每张板可打开两套流程的本地记录。回答列依次为引脚、元件数量、判断。"
             "旧版去耦没有数量字段。准确率要求引脚、判断及上拉电阻数量正确，缺陷检出还要求系统确认。", ""]
    previous = None
    for row in rows:
        name, x = row["board"], row["expected"]
        if name != previous:
            lines.extend([f"## {name} · [旧版](private/measured/{name}/old/report.md) · "
                          f"[新版](private/measured/{name}/new/report.md)", "",
                          "|网络|正确判断及数量|旧版最终回答|新版三步回答|正确性变化|新版状态|",
                          "|---|---|---|---|---|---|"])
            previous = name
        answers = []
        for arm in ARMS:
            r = row[arm]["reply"]
            answers.append(" ".join([r["at"], r.get("count","—"), r["verdict"]]))
        status = {(True,True):"保持正确",(False,False):"仍错",(True,False):"改错",(False,True):"纠正"}
        change = status[row["old"]["correct"],row["new"]["correct"]]
        state = "已检出" if row["new"]["detected"] else "待查" if row["new"]["pending"] else "未确认缺陷"
        lines.append(f"|{x['net']}|{x['verdict']} {x['count']}|{answers[0]}|{answers[1]}|{change}|{state}|")
    return "\n".join(lines)+"\n"


if __name__ == "__main__":
    store = Path(sys.argv[1])
    rows = audit(store,read(store/"paired.json"))
    if "--detail" in sys.argv[2:]:
        with (store.parent/"逐项对照.md").open("x",encoding="utf8",newline="\n") as f:
            f.write(detail(rows))
    print("verified",len(rows)*2,"net decisions")
