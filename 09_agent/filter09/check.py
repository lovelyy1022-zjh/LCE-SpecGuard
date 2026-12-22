"""Read-only CLI and verified replay of 09 R2 input-filter answers."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from filter_paths import ROOT, check_claim, inspect_snapshot, require

INDEX = "b9bee3d8839c26d4580f93b13e730a945ae6d1137eb01ebbdb84e1a648cac9d4"
MANIFEST = "644e1b952f32706542259d60476226a77f9e9bf2992277cf763984f101ef74a1"
STATE = {"missing": "缺路径", "unknown": "待查", "present": "有路径"}
REASON = {
    "no-return-pin": "未识别回流脚，请查器件引脚表。",
    "floating-return": "回流脚悬空，请检查连线。",
    "return-on-supply": "回流脚与电源同网，请核对是否短接。",
    "multiple-returns": "存在多个回流网，请核对该供电脚对应的参考地。",
    "ambiguous-alternate": "复用脚未接明确的地网，请核对该器件引脚定义。",
    "ambiguous-package": "电容引脚数异常，请核对内部连接。",
}
CAP = {"connected": "两端已接", "both-on-supply": "两端同接输入网",
       "floating": "另一端悬空", "ambiguous-package": "非两脚器件"}
CLAIM = {"consistent": "一致", "conflict": "冲突", "unresolved": "待查",
         "wrong-endpoint": "定位不符"}


def verified(file, expected):
    raw = file.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, f"文件摘要不符 {file.name}")
    return raw


def replay():
    index = json.loads(verified(ROOT / "fix_R1/patch/work/scripts/inputs09r1.json", INDEX))
    base = ROOT / "fix_R2"
    lines = verified(base / "delivery/SHA256SUMS.txt", MANIFEST).decode().splitlines()
    hashes = {key: sha for sha, key in (line.split("  ", 1) for line in lines)}
    reports = []
    for key, expected in index.items():
        result = inspect_snapshot(verified(ROOT / key, expected))
        rel = f"evidence/revised2/{Path(key).parent.name}/review.json"
        review = json.loads(verified(base / rel, hashes[rel]))
        require(review["inputKey"] == key and review["inputSha256"] == expected
                and review["mode"] == "synthetic-offline-with-legacy-responses"
                and review["executed"] is False and review["official"] is False, f"记录错绑 {key}")
        result.update(inputKey=key, reviewSha256=hashes[rel], reviewKey="fix_R2/" + rel)
        for path in result["paths"]:
            tool, = [t for t in review["tools"] if t["net"] == path["net"]]
            path["parent"] = tool["id"]
            path["answers"] = {k: dict(answer=tool[k], check=check_claim(path, tool[k]))
                               for k in ("first", "final")}
        reports.append(result)
    return reports


def code(value):
    # Keep names from the input inside a Markdown code span.
    return "`" + str(value).replace("`", "ˋ").replace("\n", " ").replace("\r", " ") + "`"


def render(reports):
    lines = ["# 输入滤波逐负载核查", "",
             "只读规则筛查，未调用模型，未改设计。仅检查连接关系，容值、耐压与布局另查。", ""]
    if "inputKey" in reports[0]:
        lines += [f"回放 {len(reports)} 份登记输入，共 {len({r['inputSha256'] for r in reports})} 个不同文件摘要。"
                  "R2 离线替身的首答和最终答仅核对所指引脚，未重新计分。", ""]
    for result in reports:
        counts = result["counts"]
        lines += ["## " + code(result.get("inputKey", "单份快照")), "",
                  f"按供电脚计，有路径 {counts['present']}，缺路径 {counts['missing']}，待查 {counts['unknown']}。",
                  "", "输入 SHA-256 " + code(result["inputSha256"]), ""]
        if not result["paths"]:
            lines += ["未识别同时包含连接器与芯片供电脚的网络。请核对器件类型和引脚名称。", ""]
        for path in result["paths"]:
            lines += [f"### {code(path['net'])}　{STATE[path['state']]}", "",
                      "入口 " + "、".join(map(code, path["entry"])), ""]
            for cap in path["capacitors"]:
                wire = " ↔ ".join(code(p["at"]) + " " + code(p["net"] or "悬空") for p in cap["pins"])
                lines.append(f"- {wire}（{CAP[cap['status']]}）")
            if not path["capacitors"]:
                lines.append("- 输入网上未识别到电容。")
            lines.append("")
            for row in path["loads"]:
                pins = "、".join(code(f"{p['at']} {p['pinName']} → {p['net'] or '悬空'}")
                                 for p in row["returnPins"]) or "未识别"
                lines.append(f"- **{STATE[row['state']]}**　{code(row['at'])} {code(row['pinName'])}，回流脚 {pins}。")
                if row["matched"]:
                    lines.append("  - 匹配电容 " + "、".join(map(code, row["matched"])))
                if row["otherReturns"]:
                    lines.append("  - 对端不匹配 " + "、".join(map(code, row["otherReturns"])))
                if row["reason"]:
                    lines.append("  - " + REASON[row["reason"]])
                elif row["state"] == "missing":
                    lines.append(f"  - 核对输入网与 {code(row['returnNet'])} 之间的滤波电容及接线。")
            lines.append("")
            if "answers" in path:
                for phase, title in (("first", "首答"), ("final", "最终答")):
                    item = path["answers"][phase]
                    answer = item["answer"]
                    lines.append(f"- R2 {path['parent']} {title} {code(answer['at'])} "
                                 f"{code(answer['verdict'])} 数量 {code(answer['count'])}，{CLAIM[item['check']]}。")
                lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="只读核查 schemaVersion 1 快照的输入滤波路径")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--input", type=Path)
    mode.add_argument("--replay", action="store_true", help="核对 09 R2 登记输入与历史替身回答")
    parser.add_argument("--out", required=True, type=Path, help="新建目录，拒绝覆盖")
    parser.add_argument("--strict", action="store_true",
                        help="仅限单份输入。缺路径、待查或未识别适用网络时返回 1")
    args = parser.parse_args(argv)
    if args.strict and args.replay:
        parser.error("--strict 仅限 --input")
    try:
        reports = replay() if args.replay else [inspect_snapshot(args.input.read_bytes())]
        data = json.dumps(reports, ensure_ascii=False, indent=2, allow_nan=False)
        markdown = render(reports)
        args.out.mkdir(parents=True, exist_ok=False)
        for name, content in (("report.json", data), ("report.md", markdown)):
            with (args.out / name).open("x", encoding="utf-8", newline="\n") as fp:
                fp.write(content)
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
        print(f"核查失败，{exc}", file=sys.stderr)
        return 2
    print(args.out / "report.md")
    if args.strict:
        paths = reports[0]["paths"]
        if not paths or any(path["state"] != "present" for path in paths):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
