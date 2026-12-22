"""09 规格取证命令行入口（用户可直接调用，也可被测试与复算脚本调用）。

用法
    # 1) 查一颗器件的规格依据（完整器件身份）
    python -X utf8 -B scripts/spec09.py query \
        --manufacturer "Samsung Electro-Mechanics" \
        --part CL10A106KP8NNNC --value 10uF --designator C1 \
        --rail 5.0 --out out/spec

    # 2) 整库核验：逐条重算原件哈希，输出状态分布
    python -X utf8 -B scripts/spec09.py verify-library --out out/spec

    # 3) 从一个冻结输入里的某颗电容直接查（只读，不传任何答案/用例信息）
    python -X utf8 -B scripts/spec09.py from-input \
        frozen/case1_clean_mcu/input.json --designator C1 --rail 5.0 --out out/spec

安全
    - 只读：不联网、不写工程、不调用模型；
    - 目标目录已存在时**不删除、不覆盖**调用者文件：只新建本次的子目录，
      已存在即报错退出（退出码 2）。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
sys.path.insert(0, str(ROOT.parent / "src"))

from lce_specguard09.facts09 import (compare_with_project_threshold,  # noqa: E402
                                     spec_field_allowlist)
from lce_specguard09.spec_store import (SpecStore, identity_of_component,  # noqa: E402
                                        spec_layers)

REAL_LIB = ROOT / "evidence09" / "spec" / "real"
SIM_LIB = ROOT / "evidence09" / "spec" / "simulated"
DERATING = 1.5


from rebuild09 import EXCERPT, get, require

class LocalEvidence(SpecStore):
    """The only pinned material is a transcription. Do not promote it to an original."""
    def __init__(self, root=REAL_LIB, **kwargs):
        get(root, 'entries.json', '29f07438df94a6cdcf0a44e1a962aabb8e4a8e49c2abd7857d5720a61b64be83')
        super().__init__(root,kind="real")

    def query(self, identity, **kwargs):
        result=super().query(identity,**kwargs)
        if result["status"]=="hit":
            source=result["sourceEntry"]
            require(source['sha256']==EXCERPT, "unknown source")
            result.update(status="excerpt-only",valueV=None,evidenceLevel="missing",
                          reason="仅命中本地产品页摘录，缺制造商原件。请核验完整料号、厂家和原表。")
        return result


def _write(out: Path, stem: str, payload: dict) -> dict:
    if Path(stem).name!=stem or ":" in stem: raise ValueError("invalid output name")
    out.mkdir(parents=True, exist_ok=False)
    jp = out / f"{stem}.json"
    mp = out / f"{stem}.md"
    if jp.exists() or mp.exists():
        raise SystemExit(f"拒绝覆盖：{jp} 或 {mp} 已存在")
    jp.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                  encoding="utf-8")
    mp.write_text(_render(payload), encoding="utf-8")
    return {"json": str(jp), "markdown": str(mp)}


def _render(doc: dict) -> str:
    lines = [f"# 规格查证：{doc.get('title') or ''}", ""]
    lines.append(f"- 证据库：{doc.get('library')}")
    lines.append(f"- 参数：{doc.get('parameter')}")
    lines.append(f"- 查询状态：{doc.get('query', {}).get('status')}")
    lines.append(f"- 证据等级：{doc.get('query', {}).get('evidenceLevel')}")
    if doc.get("query", {}).get("reason"):
        lines.append(f"- 说明：{doc['query']['reason']}")
    layers = doc.get("layers") or {}
    if layers:
        lines.append("")
        lines.append("## 分层显示")
        lines.append("")
        lines.append(f"- 工程自报：{json.dumps(layers.get('project'), ensure_ascii=False)}")
        lines.append(f"- 可核验资料：{json.dumps(layers.get('verifiable'), ensure_ascii=False)}")
        lines.append(f"- 缺证：{json.dumps(layers.get('missing'), ensure_ascii=False)}")
        lines.append(f"- 冲突：{json.dumps(layers.get('conflicts'), ensure_ascii=False)}")
        lines.append(f"- 下一步：{layers.get('nextStep')}")
        cmp_ = layers.get("comparison") or {}
        if cmp_.get("comparable"):
            lines.append("")
            lines.append("## 项目筛查比较")
            lines.append("")
            lines.append(f"- {cmp_.get('calculation')} → "
                         f"{'满足' if cmp_.get('satisfied') else '不满足'}"
                         f"（{cmp_.get('scope')}）")
    if doc.get("entries"):
        lines.append("")
        lines.append("## 逐条核验")
        lines.append("")
        for row in doc["entries"]:
            lines.append(f"- {row['entryId']}　{row.get('manufacturerPart')}"
                         f"　{row['status']}　{row.get('valueV')} V"
                         f"　{'；'.join(row.get('problems') or []) or '无问题'}")
    lines.append("")
    return "\n".join(lines)


def cmd_query(args) -> int:
    store = LocalEvidence(REAL_LIB, kind="real", allow_simulated=False)
    identity = {"designator": args.designator, "manufacturer": args.manufacturer,
                "manufacturerPart": args.part, "supplierPart": args.supplier,
                "value": args.value, "footprint": args.footprint}
    got = store.query(identity)
    layer = {"verifiable": None, "missing": [], "conflicts": []}
    if got["status"] == "hit":
        src = got.get("sourceEntry") or {}
        par = got.get("parameterEntry") or {}
        layer["verifiable"] = {
            "valueV": got["valueV"], "unit": got["unit"],
            "parameterName": par.get("name"), "conditions": par.get("conditions"),
            "documentId": src.get("documentId"), "revision": src.get("revision"),
            "page": src.get("page"), "table": src.get("table"),
            "sourceSha256": src.get("sha256"), "entryId": got.get("entryId")}
    else:
        layer["missing"] = [{"field": "ratedVoltage", "why": got.get("reason")}]
        layer["conflicts"] = got.get("conflicts") or []
    layer["comparison"] = compare_with_project_threshold(
        got.get("valueV"), args.rail, DERATING)
    payload = {"schemaVersion": "09.1", "kind": "spec-query",
               "title": args.part or args.designator,
               "library": str(REAL_LIB.relative_to(ROOT)),
               "parameter": got["parameter"],
               "query": {k: got.get(k) for k in
                         ("status", "reason", "valueV", "unit", "evidenceLevel",
                          "callIndex", "manufacturerUnverified")},
               "versions": got.get("versions") or [],
               "layers": layer,
               "allowedSpecFields": spec_field_allowlist(layer)}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    _write(Path(args.out), f"spec_{args.designator or args.part or 'query'}", payload)
    return 0


def cmd_verify_library(args) -> int:
    store = LocalEvidence(REAL_LIB, kind="real")
    lib = store.verify_library()
    sim = SpecStore(SIM_LIB, kind="simulated").verify_library()
    payload = {"schemaVersion": "09.1", "kind": "spec-library-verify",
               "manufacturerOriginalVerified": False,
               "title": "09 规格证据库整库核验",
               "library": str(REAL_LIB.relative_to(ROOT)),
               "parameter": "ratedVoltage",
               "query": {"status": "excerpt-only" if lib["allVerified"] else "entry-invalid",
                         "evidenceLevel": "missing",
                         "reason": "仅通过摘录完整性检查，缺厂家原件" if lib["allVerified"] else "存在不可核验条目"},
               "entries": [dict(x, status="excerpt-only", evidenceLevel="missing",
                             problems=["只核对摘录哈希，缺厂家原件"]) if x["status"]=="hit" else x
                           for x in lib["entries"]], "integrityCounts": lib["statusCounts"],
               "excerptIntegrity": lib["allVerified"],
               "loadProblems": lib["loadProblems"],
               "simulatedLibrary": {"library": str(SIM_LIB.relative_to(ROOT)),
                                    "entryCount": sim["entryCount"],
                                    "statusCounts": sim["statusCounts"],
                                    "note": "模拟库默认不采信，仅用于离线测试"}}
    print(json.dumps({"excerptIntegrity": lib["allVerified"],
                      "statusCounts": lib["statusCounts"],
                      "entryCount": lib["entryCount"],
                      "simulatedCount": sim["entryCount"]},
                     ensure_ascii=False))
    _write(Path(args.out), "spec_library", payload)
    return 0 if lib["allVerified"] else 1


def cmd_from_input(args) -> int:
    doc = json.loads(Path(args.input).read_text(encoding="utf-8"))
    comp = next((c for c in doc.get("components") or []
                 if c.get("designator") == args.designator), None)
    if comp is None:
        raise SystemExit(f"输入里没有位号 {args.designator}")
    store = LocalEvidence(REAL_LIB, kind="real")
    layers = spec_layers(comp, store)
    layers["comparison"] = compare_with_project_threshold(
        (layers.get("verifiable") or {}).get("valueV"), args.rail, DERATING)
    payload = {"schemaVersion": "09.1", "kind": "spec-query",
               "title": args.designator,
               "library": str(REAL_LIB.relative_to(ROOT)),
               "parameter": "ratedVoltage",
               "query": layers["query"], "versions": layers["versions"],
               "layers": layers,
               "allowedSpecFields": spec_field_allowlist(layers)}
    print(json.dumps(payload["query"], ensure_ascii=False))
    _write(Path(args.out), f"spec_{args.designator}", payload)
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="09 本地规格取证（只读）")
    sub = parser.add_subparsers(dest="cmd", required=True)
    q = sub.add_parser("query")
    q.add_argument("--manufacturer")
    q.add_argument("--part")
    q.add_argument("--supplier")
    q.add_argument("--value")
    q.add_argument("--footprint")
    q.add_argument("--designator")
    q.add_argument("--rail", type=float, default=None)
    q.add_argument("--out", required=True)
    q.set_defaults(func=cmd_query)
    v = sub.add_parser("verify-library")
    v.add_argument("--out", required=True)
    v.set_defaults(func=cmd_verify_library)
    f = sub.add_parser("from-input")
    f.add_argument("input")
    f.add_argument("--designator", required=True)
    f.add_argument("--rail", type=float, default=None)
    f.add_argument("--out", required=True)
    f.set_defaults(func=cmd_from_input)
    args = parser.parse_args(argv)
    if Path(args.out).exists(): parser.error("output exists")
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
