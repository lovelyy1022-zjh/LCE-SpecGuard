"""Write a local, drill-down Markdown report from sealed private evidence. Never publish it."""
from pathlib import Path
import sys

from summary import read, check, summarize
from audit import audit

NAMES = {"input":"输入滤波", "rating":"耐压", "bus":"上拉", "power":"去耦",
         "all":"全部", "unknown":"预期未知", "determinate":"可判定",
         "normal":"正常对照", "defects":"注入缺陷"}


def show(answer):
    if not answer:
        return "无唯一有效引用"
    return " ".join(answer[k] for k in ("at","citation","verdict","count") if k in answer)


def detail(archive, scored):
    root = archive/"holdout09"
    result = read(scored/"paired.json")
    s = summarize(result)
    audit(archive, result)
    g = s["groups"]["all"]
    lines = ["# 本机定向复核逐项结果", "",
             f"共 {s['boards']} 张合成板、{g['n']} 项。首答正确 {g['first']} 项，复核后正确 {g['final']} 项。"
             f"纠正 {g['gained']} 项，原本正确后改错 {g['lost']} 项。共执行 {s['executed']} 次设计操作。", "",
             "|类别|首答正确|复核后正确|变化（百分点）|复核对象|纠正|改错|",
             "|---|---:|---:|---:|---:|---:|---:|"]
    for key, group in s["groups"].items():
        lines.append(f"|{NAMES[key]}|{group['first']}/{group['n']}|{group['final']}/{group['n']}|"
                     f"{group['deltaPP']:+.2f}|{group['rechecked']}|{group['gained']}|{group['lost']}|")
    lines += ["", "前四行按任务分组。可判定与预期未知合计等于全部，正常对照和注入缺陷合计等于可判定。",
              "", "点击板号查看实际复核范围和引用过的端点。引用错脚、漏答或重复引用均无法给对应对象记分。"
              "耐压条目保留证据编号。上拉、去耦按网络评分，可接受的器件脚列在对象栏。", ""]
    for name, board in result["boards"].items():
        rows = read(scored/(name+".json"))["rows"]
        correct = sum(x["final"] for x in rows)
        lines += [f"## [{name}](private/measured/{name}/report.md) · 最终 {correct}/{len(rows)}", "",
                  "|类别|对象|预期与数量|首答|最终采用的回答|来源|变化|",
                  "|---|---|---|---|---|---|---|"]
        for x, item in zip(rows, board["items"], strict=True):
            key = x["expected"]
            check((x["first"],x["final"]) == (item["first"],item["final"]), "private/public mismatch")
            loc = key["net"]+" "+(key.get("at") or " / ".join(key["allowed"]))
            source = "复核" if item["rechecked"] else "首答"
            state = {(True,True):"保持正确", (True,False):"改错", (False,True):"纠正", (False,False):"未答对"}
            lines.append(f"|{NAMES[key['task']]}|{loc}|{key['verdict']} {key.get('count','')}|"
                         f"{show(x['firstAnswer'])}|{show(x['finalAnswer'])}|{source}|"
                         f"{state[x['first'],x['final']]}|")
        lines.append("")
    with (root/"逐项结果.md").open("x", encoding="utf8", newline="\n") as f:
        f.write("\n".join(lines))


if __name__ == "__main__":
    detail(Path(sys.argv[1]), Path(sys.argv[2]))
