"""08 可信操作报告 CLI。默认只读，不含任何可触发实际写入的开关。

用法
    # 2) 读入既有事务目录（可指定要核对的事务 ID）
    python -X utf8 -B scripts/report08.py transaction <目录> \
        --transaction-id <id> --out out/

    # 3) 读入已汇总的 bundle.json
    python -X utf8 -B scripts/report08.py bundle <bundle.json> --out out/

    # 4) 替身自检：覆盖仅建议、预检通过未执行、零动作、执行后失败、恢复未知、
    #    未确认关闭、串错事务、缺字段、摘要误称成功（不触发任何写入）
    python -X utf8 -B scripts/report08.py selftest --out out/

安全
    - 本入口只读 JSON 证据并渲染报告；没有 --apply / --write / --execute 一类参数；
    - 不导入编辑器桥接与补丁执行器。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lce_specguard import trusted_report  # noqa: E402
def _emit(result: dict, out: Path, stem: str) -> int:
    rep = result["report"]
    print(f"报告已生成：{result['markdown']}")
    print(f"同源 JSON：{result['json']}")
    print(f"事务 {rep.get('transactionId')}；无法确认字段 "
          f"{rep['counts']['unconfirmedFields']} 个；冲突 {rep['counts']['conflicts']} 处")
    for line in rep["conclusion"]["sentences"]:
        print("  -", line)
    return 0


def cmd_review(args) -> int:
    """从冻结 input.json 直接输出只读审查报告；或离线渲染既有 review.json。"""
    # R5-2：报告的耐压子条目关联/比较关系在非冻结展示层修正（不改冻结 src）。
    import review_display08 as review_report08

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.render:
        review = review_report08.load_review(Path(args.render))
        source = f"rendered from {args.render}"
    else:
        review = _run_readonly_review(Path(args.input), out)
        source = f"read-only review of {args.input}"
    result = review_report08.write_report(review, out, stem="review_report")
    rep = result["report"]
    print(f"只读审查报告：{result['markdown']}")
    print(f"同源 JSON：{result['json']}")
    print(f"来源：{source}")
    s = rep["summary"]
    # 本次动作（渲染/只读审查）与原始记录的属性分开报，避免「全程没写」的误读
    print(f"本次仅渲染={s.get('renderOnly')}；"
          f"原始记录 writable={s.get('sourceWritable')} "
          f"executed={s.get('sourceExecuted')} 完成={s['finalized']}；"
          f"已确认 {s['confirmedCount']}、未确认 {s['unconfirmedCount']}、"
          f"待查 {s['pendingCount']}、被拒动作 {s['rejectedCount']}；"
          f"仅只读预检通过 {s['preflightPassed']} 条")
    if rep.get("operationReport"):
        print(rep["operationReport"]["summary"])
    return 0


def _run_readonly_review(input_path: Path, out: Path) -> dict:
    """在快照上跑一次只读审查（不写工程、不调用写接口）。"""
    from lce_specguard import review08 as engine
    from lce_specguard.agent_loop import SnapshotSource

    data = json.loads(input_path.read_text(encoding="utf-8"))
    source = SnapshotSource(data)
    work = out / "traces"
    work.mkdir(parents=True, exist_ok=True)
    report = engine.review(source, engine.Local(work), work)
    (out / "review.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def cmd_transaction(args) -> int:
    out = Path(args.out)
    bundle = trusted_report.load_bundle(Path(args.path),
                                        requested_id=args.transaction_id)
    (out / "inputs").mkdir(parents=True, exist_ok=True)
    (out / "inputs" / "bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    result = trusted_report.write_report(bundle, out, stem="transaction_report")
    return _emit(result, out, "transaction_report")


def cmd_bundle(args) -> int:
    out = Path(args.out)
    bundle = trusted_report.load_bundle(Path(args.path),
                                        requested_id=args.transaction_id)
    result = trusted_report.write_report(bundle, out, stem="bundle_report")
    return _emit(result, out, "bundle_report")


def cmd_selftest(args) -> int:
    from lce_specguard.selftest08 import run_selftest

    out = Path(args.out)
    summary = run_selftest(out)
    if not args.verbose:
        for r in summary["results"]:
            failed = [k for k, v in r["checks"].items() if not v]
            print(f"{r['case']:24s} {'PASS' if r['passed'] else 'FAIL ' + str(failed)}")
        print(f"替身自检 {summary['passedCount']}/{summary['caseCount']} "
              f"allPassed={summary['allPassed']}")
    else:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["allPassed"] else 1


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="08 可信操作报告（默认只读）")
    sub = parser.add_subparsers(dest="command", required=True)

    p_tx = sub.add_parser("transaction", help="读入既有事务目录")
    p_tx.add_argument("path")
    p_tx.add_argument("--transaction-id", default=None)
    p_tx.add_argument("--out", default="out/transaction")
    p_tx.set_defaults(func=cmd_transaction)

    p_b = sub.add_parser("bundle", help="读入已汇总的 bundle.json")
    p_b.add_argument("path")
    p_b.add_argument("--transaction-id", default=None)
    p_b.add_argument("--out", default="out/bundle")
    p_b.set_defaults(func=cmd_bundle)

    p_r = sub.add_parser("review", help="只读审查报告：冻结 input.json 或渲染既有 review.json")
    p_r.add_argument("--input", default=None, help="冻结的 input.json（会真跑一次只读审查）")
    p_r.add_argument("--render", default=None, help="既有 review.json（离线渲染，不再推理）")
    p_r.add_argument("--out", default="out/review")
    p_r.set_defaults(func=cmd_review)

    p_s = sub.add_parser("selftest", help="替身自检（不触发写入）")
    p_s.add_argument("--out", default="out/selftest")
    p_s.add_argument("--verbose", action="store_true")
    p_s.set_defaults(func=cmd_selftest)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
