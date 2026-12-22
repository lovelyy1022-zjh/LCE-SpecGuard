"""Read the answer key only after sealing and reproducing every model transcript."""
from collections import defaultdict
import sys
from pathlib import Path

from agent import HERE, ROOT, legacy, render, require, save, write_run, proto
from batch import verify, sha, manifest, OUT, canonical
from run import read, reconstruct

TRACKS = ["first","final","supported"]


def grade(key, result):
    labels, rows, defects = key["labels"], [], []
    for label in labels:
        net, task, v = label["net"], label["task"], label["verdict"]
        tool, = [x for x in result["tools"] if x["net"] == net]
        rec = result["ratings"].get(net, {})
        allowed = label.get("allowed") or [label["at"]]
        row = dict(expected=label, parent=rec.get("parent") if task=="rating" else tool["id"])
        if v in legacy.CATEGORIES:
            defects.append(dict(id=net+"@"+allowed[0], match=dict(categories=[legacy.CATEGORIES[v]],
                nets=[net],location=dict(kind="pairs",pairs=[at.split(".") for at in allowed]))))
        for phase in ("first","final"):
            if task == "rating":
                source = rec.get("first") if phase=="first" else (
                    rec.get("second") if rec.get("triggered") else rec.get("first"))
                answer = (source or {}).get(label["at"])
            elif task == "input":
                choices = [a for a in tool.get(phase,[]) if a.get("at") in allowed]
                answer = choices[0] if len(choices)==1 else None
            else:
                answer = tool.get(phase)
            correct = bool(answer and answer.get("at") in allowed and answer.get("verdict")==v
                           and ("count" not in label or answer.get("count")==label["count"]))
            row[phase] = correct
            row[phase+"Answer"] = answer
        # Unknown is an abstention, graded for correctness only, never a confirmation.
        if v in ("RATING_UNKNOWN","evidence_missing"):
            row["supported"] = None
        elif v in legacy.CATEGORIES:
            row["supported"] = row["final"] and any(
                f["confirmed"] and f["net"]==net and f["category"]==legacy.CATEGORIES[v]
                and f["evidence"] in allowed for f in result["findings"])
        elif task == "rating":
            row["supported"] = row["final"] and rec["final"][label["at"]]==v
        elif task == "input":
            row["supported"] = row["final"] and any(
                a["at"] in allowed and c=="consistent"
                for a,c in zip(tool.get("final",[]),tool.get("finalChecks",[])))
        else:
            row["supported"] = row["final"] and not any(p["parent"]==tool["id"] for p in result["pending"])
        rows.append(row)
    sys.path.insert(0,str(ROOT.parent/"scripts"))
    from agent_review import score_findings
    confirmed = [f for f in result["findings"] if f["confirmed"]]
    legacy_score = score_findings("case2_injected",confirmed,dict(defects=defects),
                                 finalized=result["finalized"], proposals=result["proposals"])
    return dict(rows=rows, legacyScore=legacy_score, finalized=result["finalized"],
                pending=result["pending"], failures=result["failures"], findings=result["findings"],
                proposals=result["proposals"], eligible=result["eligible"], rejected=result["rejected"],
                requests=len(result["requests"]), executed=result["executed"])


def summarize(cases):
    totals = {}
    for task in ("input","rating","bus","power","all"):
        rows = [r for c in cases.values() for r in c["rows"] if task=="all" or r["expected"]["task"]==task]
        totals[task] = {k:[sum(x[k] is True for x in rows),sum(x[k] is not None for x in rows)] for k in TRACKS}
    return totals


def evaluate(seal, dest):
    stamp = HERE/"sealed_run.json"
    require(sha(stamp)==seal, "untrusted results")
    evidence = read(stamp)
    require(manifest(OUT)==evidence["records"], "raw evidence changed")
    lock = verify(evidence["lock"])
    blocked = set(lock["previous"])
    runs = {}
    dest.mkdir(parents=True,exist_ok=False)
    for name, meta in lock["inputs"].items():
        folder = OUT/name
        run = reconstruct((HERE/"bench"/(name+".json")).read_bytes(),folder)
        require(not run["executed"] and len(run["requests"])<=meta["chatLimit"],"operation/budget")
        for rec in run["requests"]:
            fp = canonical(rec["request"])
            require(fp not in blocked,"repeated prompt")
            blocked.add(fp)
        restored = dest/name
        restored.mkdir()
        write_run(restored,run)
        for file in ("report.md","review.json"):
            require(sha(restored/file)==sha(folder/file), "replay mismatch "+name)
        runs[name] = run
    require(sha(HERE/"sealed.json")==lock["scoringKey"],"wrong key")
    keys = read(HERE/"sealed.json")
    require(keys.keys()==runs.keys() and all(k["sha256"] == runs[n]["inputSha256"] for n,k in keys.items()),"key binding")
    cases = {n:grade(key,runs[n]) for n,key in keys.items()}
    totals = summarize(cases)
    save(dest/"scores.json",dict(ready=False, recordSeal=seal, totals=totals,cases=cases))
    lines = ["# 09 新合成电路本机单批评测", "", "首答、复核后均要求位置与判定一致，涉及数量时一并核对。"
             "证据支持列排除预期缺证项。正常路径计为正确筛查，不计为检出缺陷。", "",
             "|项目|首答|复核后|证据支持|","|---|---:|---:|---:|"]
    for k, stats in totals.items():
        title = dict(input="逐负载滤波", rating="逐颗耐压", bus="上拉", power="去耦", all="合计")[k]
        lines.append("|"+title+"|"+"|".join(f"{a}/{b}" for a,b in stats.values())+"|")
    for n, c in cases.items():
        lines += ["", f"## [{n}]({n}/report.md)", "",
            f"请求 {c['requests']} 次，预检可用 {c['eligible']}，执行 {c['executed']}，待查 {len(c['pending'])} 项。",""]
        for row in c["rows"]:
            x = row["expected"]
            def fmt(obj):
                return "无有效回答" if not obj else " ".join(str(obj[k]) for k in ("at","verdict","count") if k in obj)
            lines.append(f"- {x['net']} {x.get('at') or x.get('allowed')} 预期 {x['verdict']}，"
                         f"首答 {fmt(row['firstAnswer'])}，最终 {fmt(row['finalAnswer'])}，"
                         +("命中" if row["final"] else "未命中"))
    (dest/"scores.md").write_text("\n".join(lines)+"\n",encoding="utf8")
    print(totals)


if __name__=="__main__":
    evaluate(sys.argv[1],Path(sys.argv[2]))
