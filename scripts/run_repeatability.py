"""任务书05 §4.2 重复性实验：上拉/去耦各 N 次独立真实流程，全披露。
只证明确定性执行与恢复重复性，不代表模型推理稳定性。证据 logs/repeatability/。"""
from __future__ import annotations
import argparse, json, statistics, sys, time
from pathlib import Path
WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases", WS / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
from demo import run_flow, evaluate_result, close_session, close_problem  # noqa: E402
from lce_specguard import LcedaCli  # noqa: E402


def judge(kind: str, r: dict) -> tuple[bool, str | None]:
    """逐笔判定，异常不外抛：回读结构异常按该笔失败记录，保证汇总仍可落盘。

    返回 (是否通过, 错误说明)。r 本身不带 error 时也要能承受 evaluate_result 抛错。
    """
    if r.get("error"):
        return False, f"执行错误：{r['error']}"
    try:
        ok, problems = evaluate_result(kind, r)
    except Exception as exc:  # noqa: BLE001 - 结构异常必须留痕而不是崩栈
        return False, f"回读判定异常：{type(exc).__name__}: {exc}"
    if ok:
        return True, None
    return False, "；".join(problems) if problems else "未达成预期"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", choices=["pullup", "decoupling"], required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--name-prefix", default="tx_rep")
    args = ap.parse_args()
    if args.runs < 1:
        ap.error("--runs 必须为正整数")
    cli = LcedaCli(); sess = cli.open_project("sandbox_demo")
    results = []
    try:
        for i in range(1, args.runs + 1):
            stamp = int(time.time())
            name = f"{args.name_prefix}_{args.kind}{i}_{stamp}"
            try:
                r = run_flow(args.kind, cli, sess, name)
                r["run"] = i
                results.append(r)
            except Exception as exc:  # noqa: BLE001 - 失败也保留
                results.append({"kind": args.kind, "run": i, "projectName": name, "error": str(exc)})
                print(f"[repeat:{args.kind}#{i}] FAILED: {exc}", flush=True)
    finally:
        # 关闭失败既不能中断汇总与证据落盘，也不能被当作成功。
        close = close_session(cli, sess, f"repeat:{args.kind}")
    times = [r["elapsedSec"] for r in results if isinstance(r.get("elapsedSec"), (int, float))]
    judged = [(r, judge(args.kind, r)) for r in results]
    verified = sum(1 for _, (ok, _) in judged if ok)
    close_issue = close_problem(close)
    summary = {"kind": args.kind, "runs": results,
               "semanticPassed": sum(1 for r in results if r.get("semanticRepairVerified") is True),
               "fullyVerifiedPassed": verified,
               "medianElapsedSec": statistics.median(times) if times else None,
               "sessionClose": close}
    # 逐笔判定留痕：失败/异常原因单独成列，便于离线核查，不依赖标准输出。
    summary["verdicts"] = [{"run": r.get("run"), "projectName": r.get("projectName"),
                            "passed": ok, "reason": why} for r, (ok, why) in judged]
    failed = [v for v in summary["verdicts"] if not v["passed"]]
    if failed:
        summary["failedRuns"] = failed
    if close_issue:
        summary["closeProblem"] = close_issue
    out = WS / "logs" / "repeatability" / f"{args.kind}_{int(time.time())}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[repeat:{args.kind}] semanticPassed={summary['semanticPassed']}/{len(results)} "
          f"fullyVerified={verified}/{len(results)} "
          f"median={summary['medianElapsedSec']}s 证据={out}")
    if failed:
        for v in failed:
            print(f"[repeat:{args.kind}#{v['run']}] 未达成预期：{v['reason']}")
    if close_issue:
        print(f"[repeat:{args.kind}] 未达成预期：{close_issue}")
    return 0 if (verified == len(results) and not close_issue) else 1


if __name__ == "__main__":
    raise SystemExit(main())
