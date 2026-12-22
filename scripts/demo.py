"""LCE-SpecGuard 演示统一入口（任务书05 §4.1）。

模式：
  --offline            离线检查：不打开 EDA、不写工程（编译/schema 同步/门禁状态）。
  --real pullup        真实演示：新建一次性工程，删上拉构造真缺陷 -> 补丁+语义验证 -> 演示回滚。
  --real decoupling    同上（网络级缺去耦）。
  --real negative      负例：仅改耐压属性（型号未变）不得获得语义修复成功。
真实模式在首次写入前打印工程名/UUID/用途；拒绝指向注册基准与 555 板。
"""
from __future__ import annotations
import argparse, json, sys, time
from pathlib import Path
WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

PROTECTED_NAMES = {"555呼吸灯板"}

# 负例的预设契约：只改耐压属性（型号不变）必须命中这一类别与器件，
# 且因器件库身份未变而被拒绝——不得以其它类别/其它器件的失败冒充负例成立。
NEGATIVE_CATEGORY = "insufficient_voltage_derating"
NEGATIVE_DESIGNATOR = "C1"
NEGATIVE_EXPECTED_RATING = "6.3V"
NEGATIVE_EXPECTED_SETUP_STATUS = "COMMITTED"
NEGATIVE_REASONS = (
    "器件库身份未变（未实际换料）：仅修改工程字段不能证明耐压提升",
    "制造商型号未变：仅改电压属性/描述不能证明器件耐压提升",
)
VERIFY_CHECKS = {"ercState": "passed", "netlistReadPassed": True, "expectedChangesPassed": True}

# 正例的桥接契约：与语义验证器在真实事务中使用的目标一致。
# 期望值用「同单位解析规则」比较（见 _bridge_identity_problems），不做字符串相等。
BRIDGE_CONTRACT = {
    "pullup": {"category": "missing_pullup", "designator": "R91",
               "part": "0603WAF4701T5E", "value": "4.7k", "kind": "resistor",
               "nets": ["3V3", "I2C_SCL"]},
    "decoupling": {"category": "missing_decoupling", "designator": "C91",
                   "part": "0603B104K500NT", "value": "100nF", "kind": "capacitor",
                   "nets": ["3V3", "GND"]},
}


def result_fields(r: dict) -> dict:
    """演示、重复实验和录制共用事务回读。"""
    ver = r.get("verification") or {}
    return {"transactionId": r.get("transactionId"), "transactionDir": r.get("transactionDir"),
            "status": r.get("status"), "semanticRepairVerified": ver.get("semanticRepairVerified"),
            "semanticTargets": (ver.get("semanticVerification") or {}).get("targets"),
            "rollbackVerified": (r.get("rollback") or {}).get("verified"),
            "pcb": r.get("pcb"), "errors": r.get("errors"), "erc": ver.get("erc"),
            "checks": {key: ver.get(key) for key in (*VERIFY_CHECKS, "barriersPassed")}}


def close_session(cli, sess, kind: str) -> dict:
    """关闭会话并按 CLI 真实信封约定判定结果，失败不得被吞掉。

    `LcedaCli.close` 返回 `run()` 解析后的 JSON 信封：只有 `ok is True` 才算
    会话已确认关闭；抛异常、`ok` 缺失/为假、返回非字典都记为未确认。
    返回 `{"attempted", "closed", "error"}`，由调用方并入自身判定，绝不用它
    覆盖或替代此前已有的失败结论。
    """
    info = {"attempted": False, "closed": None, "error": None}
    if cli is None or sess is None:
        return info
    info["attempted"] = True
    try:
        envelope = cli.close(sess)
    except Exception as exc:  # noqa: BLE001 - 关闭异常必须显式保留
        info["closed"] = False
        info["error"] = f"{type(exc).__name__}: {exc}"
    else:
        if isinstance(envelope, dict) and envelope.get("ok") is True:
            info["closed"] = True
        else:
            info["closed"] = False
            if isinstance(envelope, dict):
                err = envelope.get("error")
                info["error"] = f"ok={envelope.get('ok')!r}" + (f": {err}" if err else "")
            else:
                info["error"] = f"返回信封非字典（{type(envelope).__name__}）"
    if info["closed"] is False:
        print(f"[demo:{kind}] 关闭会话失败：{info['error']}")
    return info


def close_problem(close: dict) -> str | None:
    """把关闭结果转成一条未达成原因；已确认关闭或无会话时返回 None。"""
    if not close.get("attempted") or close.get("closed") is True:
        return None
    return f"会话关闭未确认（{close.get('error') or 'close 未返回 ok=true'}）"


def _expected_rejection(errors) -> bool:
    if not isinstance(errors, list) or len(errors) != 1 or not isinstance(errors[0], dict):
        return False
    err = errors[0]
    prefix = "复验未通过: "
    msg = err.get("error")
    if err.get("stage") != "verify" or not isinstance(msg, str) or not msg.startswith(prefix):
        return False
    try:
        checks = json.loads(msg[len(prefix):])
    except ValueError:
        return False
    return (checks == VERIFY_CHECKS and checks["netlistReadPassed"] is True
            and checks["expectedChangesPassed"] is True)



def active_sessions(cli) -> list:
    """4.1.128 会保留 closed 的历史条目。查询失败或未知状态均不可当作空闲。"""
    response = cli.run(["session", "list"])
    if response.get("ok") is not True or not isinstance(response.get("value"), list):
        raise RuntimeError("无法确认 CLI 会话清单")
    return [s for s in response["value"] if s.get("status") != "closed"]


def _registry_names() -> set[str]:
    try:
        reg = json.loads((WS / "tests" / "cases" / "projects_registry.json").read_text(encoding="utf-8"))
        names = set()
        for case in (reg.get("cases") or {}).values():
            if isinstance(case, dict) and case.get("projectName"):
                names.add(str(case["projectName"]).lstrip("/"))
        return names
    except Exception:
        return set()


def _assert_safe_name(name: str) -> None:
    bad = _registry_names() | PROTECTED_NAMES
    if name in bad or any(b and b in name for b in bad):
        raise SystemExit(f"拒绝：演示工程名 '{name}' 命中注册基准/555 板，禁止指向正式工程")


def run_offline() -> int:
    import py_compile
    ok = True
    for f in sorted((WS / "src" / "lce_specguard").glob("*.py")):
        py_compile.compile(str(f), doraise=True)
    print(f"[offline] 编译通过: src/lce_specguard/*.py")
    from lce_specguard import TOOL_SCHEMAS
    gen = json.loads((WS / "docs" / "mcp_tools.generated.json").read_text(encoding="utf-8"))
    sync = gen == TOOL_SCHEMAS
    print(f"[offline] MCP schema 与生成文档一致: {sync}（{len(TOOL_SCHEMAS)} 工具）")
    ok &= sync
    cfg = json.loads((WS / "configs" / "models_benchmark.json").read_text(encoding="utf-8"))
    validated = cfg.get("datasetValidation", {}).get("validated")
    print(f"[offline] datasetValidation.validated = {validated}（预期 False）")
    ok &= validated is False
    print("[offline] 未打开 EDA、未写入任何工程")
    return 0 if ok else 1


def _props(tk, des):
    for c in tk.sch_read().get("components") or []:
        if c.get("designator") == des:
            return c.get("otherProperty") or {}
    return {}


def run_flow(kind: str, cli, sess, name: str) -> dict:
    from lce_specguard.patch import PatchExecutor
    from builder import CaseBuilder
    from build_case1 import CASE1_BOM, build_netlist
    _assert_safe_name(name)
    print(f"[demo:{kind}] 拟建一次性演示工程 name={name} 用途={kind}（首次写入前确认）", flush=True)
    t0 = time.time()
    b = CaseBuilder(cli, sess.session_id, logger=print)
    b.create_project(name.rsplit("_", 1)[0], name)
    print(f"[demo:{kind}] 工程已创建 name={b.project_name} uuid={b.project_uuid}", flush=True)
    board = b.create_board()
    if board.get("partCount", 0) != 0:
        raise RuntimeError("目标板非空，拒绝继续")
    tk = b.attach()
    b.place_all(CASE1_BOM)
    build_netlist(b, tk)
    tk.barriers()
    ex = PatchExecutor(tk, logger=print)

    return execute_case(kind, tk, ex, b.project_name, t0)


def execute_case(kind, tk, ex, name, t0, mark=lambda _event: None):
    """只在已经核验的一次性工程上执行。录制与命令行走同一条补丁路径。"""
    _assert_safe_name(name)

    def remove(des):
        mark(f"remove_{des}")
        pid = tk._find_component(des)["primitiveId"]
        tk.sch_remove(component_ids=[pid], with_wires=True)
        tk.barriers()

    out = {"kind": kind, "projectName": name, "projectUuid": tk.project_id}
    if kind == "pullup":
        remove("R4")  # 构造真缺上拉（SCL）
        # 显式锁定与 R4 相同的 4.7k 料号，禁止只改 Value/默认 5.1k 料号冒充。
        mark(f"{kind}_patch_begin")
        r = ex.apply([{"op": "add_pullup", "at": "U2.PB6", "to": "3V3", "value": "4.7k",
                       "keyword": "0603WAF4701T5E", "designator": "R91"}],
                     rollback_after_verify=True,
                     semantic_targets=[{"targetId": f"{name}-pullup", "category": "missing_pullup", "net": "I2C_SCL",
                                        "supplyNet": "3V3", "expectedPartKeyword": "0603WAF4701T5E",
                                        "expectedValue": "4.7k"}])
    elif kind == "decoupling":
        remove("C3"); remove("C6")  # 构造真网络级缺去耦（3V3）
        mark(f"{kind}_patch_begin")
        r = ex.apply([{"op": "add_decoupling", "at": "U2.VDD_1", "to": "GND", "value": "100nF", "designator": "C91"}],
                     rollback_after_verify=True,
                     semantic_targets=[{"targetId": f"{name}-dec", "category": "missing_decoupling", "net": "3V3",
                                        "expectedPartKeyword": "0603B104K500NT", "expectedValue": "100nF"}])
    elif kind == "negative":
        mark("negative_setup_begin")
        setup = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
        out["setupTransactionId"] = setup.get("transactionId")
        out["setupStatus"] = setup.get("status")
        out["setupErrors"] = setup.get("errors")
        out["setupRatingBefore"] = _props(tk, "C1").get("Voltage Rating")
        # 准备步骤必须真实提交并回读为 6.3V；失败时不得继续把“未见效”当作负例成立。
        if (out["setupStatus"] != NEGATIVE_EXPECTED_SETUP_STATUS
                or not out["setupTransactionId"] or out["setupErrors"] != []
                or str(out["setupRatingBefore"]) != NEGATIVE_EXPECTED_RATING):
            raise RuntimeError(
                "耐压反例准备步骤未成功: "
                f"setupStatus={out['setupStatus']!r} setupRatingBefore={out['setupRatingBefore']!r} "
                f"setupErrors={out['setupErrors']!r}")
        mark(f"{kind}_patch_begin")
        r = ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "25V"}}],
                     semantic_targets=[{"targetId": f"{name}-rating", "category": "insufficient_voltage_derating",
                                        "designator": "C1", "net": "VBUS", "thresholdV": 7.5}])
        out["ratingAfter"] = _props(tk, "C1").get("Voltage Rating")
    else:
        raise SystemExit(f"未知模式: {kind}")
    mark(f"{kind}_end")
    out.update(result_fields(r))
    out["elapsedSec"] = round(time.time() - t0, 1)
    print(f"[demo:{kind}] 完成 status={out['status']} semantic={out['semanticRepairVerified']} "
          f"rollbackVerified={out['rollbackVerified']} elapsed={out['elapsedSec']}s", flush=True)
    return out


def _evidence_rows(t: dict) -> list[dict] | None:
    """取出 target.evidence 的元素列表；结构不合法返回 None（调用方按证据不足处理）。"""
    ev = t.get("evidence")
    if not isinstance(ev, list) or not ev:
        return None
    if not all(isinstance(e, dict) for e in ev):
        return None
    return ev


def _target_shape_problem(t) -> str | None:
    """target 元素本身的类型校验：必须是非空 dict。"""
    if not isinstance(t, dict):
        return f"语义目标元素类型非法（{type(t).__name__}）"
    return None


def _loads_problem(rows: list[dict]) -> str | None:
    """原负载证据：恰好一条，count 必须是正整数（拒绝字符串 "0" 等真值型伪证据），
    violations 必须是空列表。真实生成器给 int（semantic_verification.py:326）。"""
    loads = [e for e in rows if e.get("check") == "protected_loads"]
    if len(loads) != 1:
        return "缺少原负载保留证据"
    count = loads[0].get("count")
    if type(count) is not int or count <= 0:
        return f"原负载计数非法（count={count!r}，要求正整数）"
    if loads[0].get("violations") != []:
        return "原负载存在违规"
    return None


def _value_problem(actual, expected, kind: str) -> str | None:
    """用语义验证器的权威解析器按同一单位规则比较数值。

    真实生成器（semantic_verification.identity_conflicts 第 131-133 行）就是以
    parse_resistance_ohms / parse_capacitance_uf 解析后按相对容差比较；
    这里复用同一套函数，避免另立一套宽松/严苛的判据。
    """
    from lce_specguard.semantic_verification import (parse_capacitance_uf,
                                                     parse_resistance_ohms)
    parse = parse_resistance_ohms if kind == "resistor" else parse_capacitance_uf
    got, want = parse(actual), parse(expected)
    if got is None:
        return f"回读数值无法解析（value={actual!r}）"
    if want is None:
        return f"目标数值无法解析（expected={expected!r}）"
    if abs(got - want) > max(1e-12, abs(want) * 1e-6):
        return f"回读数值与目标矛盾（value={actual!r} 不等于 {expected!r}）"
    return None


def _nets_problem(actual, expected: list[str]) -> str | None:
    """found.nets 必须是字符串列表，且与期望网名集合一致。

    真实生成器给 `sorted(str(n) for n in nets ...)`（semantic_verification.py:172），
    即字符串列表。字典/字符串等容器虽然 sorted() 不报错，但语义上不是网名列表，
    必须显式拒绝，不能只比较键。
    """
    if not isinstance(actual, list):
        return f"回读网络不是列表（nets 类型 {type(actual).__name__}）"
    if not all(isinstance(n, str) for n in actual):
        return "回读网络元素含非字符串"
    if sorted(actual) != sorted(expected):
        return f"回读网络不符（nets={sorted(actual)!r} != {sorted(expected)!r}）"
    return None


def _bridge_identity_problems(found: dict, contract: dict) -> list[str]:
    """桥接证据的完整校验：位号、型号、网络、数值、冲突列表。

    这是 demo 与 repeat 两个入口共用的唯一判据（repeat 通过 evaluate_result 间接调用），
    覆盖审计第 4 节点名的四类误放行中的三类：nets 容器、数值矛盾、冲突列表类型。
    """
    problems: list[str] = []
    if found.get("designator") != contract["designator"]:
        problems.append("回读位号、型号或网络不符")
        return problems  # 位号不符时后续按该器件比较无意义
    if found.get("componentName") != contract["part"]:
        problems.append("回读位号、型号或网络不符")
    nets = _nets_problem(found.get("nets"), contract["nets"])
    if nets:
        problems.append(nets)
    value = _value_problem(found.get("value"), contract["value"], contract["kind"])
    if value:
        problems.append(value)
    if found.get("identityConflicts") != []:
        problems.append(f"型号/规格冲突：{found.get('identityConflicts')!r}")
    return problems


def evaluate_result(kind: str, result: dict) -> tuple[bool, list[str]]:
    """按真实结果判定演示是否达成预期；返回 (是否达成, 未达成的具体原因)。

    正例：事务终态 ROLLED_BACK + 语义修复成功 + 回滚核验通过 + ERC 0 error + 无错误 +
          语义目标 passed 且修复后桥接无型号/规格冲突。
    负例：预设成功（耐压改到 6.3V 已提交）+ 语义目标命中指定类别与器件 +
          以“器件库身份未变”被真实拒绝 + 事务恢复原值 + 回滚核验通过。
    任一条不满足即视为未达成（退出码非 0）；异常、缺字段、其它类别的失败都不得计作成功。
    """
    problems: list[str] = []
    # ERC 必须是 dict：list/字符串等容器冒充会让 .get 抛错或静默取到默认值。
    erc = result.get("erc")
    if not isinstance(erc, dict):
        problems.append(f"ERC 证据类型非法（{type(erc).__name__}，要求字典）")
        erc = {}
    if type(erc.get("errorCount")) is not int or erc["errorCount"] != 0:
        problems.append(f"ERC 错误计数异常（{erc.get('errorCount')!r}）")
    # 05A 收尾：checks 的四个布尔在 result 内没有等价来源（result.erc 只含
    # errorCount/warningCount/gatePassed），真实 result_fields 固定生成该键。
    # 故「键缺失」一律按证据不足处理，不再为旧替身 stub 留兼容空缺。
    checks = result.get("checks")
    if not isinstance(checks, dict):
        problems.append("缺少复验证据（checks 字段缺失或非字典）")
    elif (checks.get("ercState") != "passed" or any(checks.get(k) is not True for k in
            ("barriersPassed", "netlistReadPassed", "expectedChangesPassed"))):
        problems.append("等待屏障、ERC、网表或预期变化复验未通过")
    if kind == "negative":
        if not result.get("transactionId") or result["transactionId"] == result.get("setupTransactionId"):
            problems.append("缺少独立的反例事务")
        if result.get("setupStatus") != NEGATIVE_EXPECTED_SETUP_STATUS:
            problems.append(f"预设未提交（setupStatus={result.get('setupStatus')!r}）")
        if not result.get("setupTransactionId"):
            problems.append("预设事务缺失 transactionId")
        if result.get("setupErrors") != []:
            problems.append(f"预设步骤存在错误：{result.get('setupErrors')!r}")
        if str(result.get("setupRatingBefore")) != NEGATIVE_EXPECTED_RATING:
            problems.append(f"预设未回读为 6.3V（setupRatingBefore={result.get('setupRatingBefore')!r}）")
        if result.get("semanticRepairVerified") is not False:
            problems.append(f"语义未判失败（semanticRepairVerified={result.get('semanticRepairVerified')!r}）")
        # 负例的 semanticTargets 同样必须严格校验容器与元素类型：
        # 缺键/None/非列表按数量异常处理，元素非 dict 直接判非法，不得让 .get 抛错。
        targets = result.get("semanticTargets")
        if not isinstance(targets, list):
            problems.append(f"语义目标数量异常（{type(targets).__name__}，要求列表）")
            targets = []
        if len(targets) != 1:
            problems.append(f"语义目标数量异常（{len(targets)}）")
        t = None
        rows = None
        if len(targets) == 1:
            candidate = targets[0]
            shape = _target_shape_problem(candidate)
            if shape:
                problems.append(shape)
            else:
                rows = _evidence_rows(candidate)
                if rows is None:
                    problems.append("负例语义目标证据结构非法（evidence 非非空字典列表）")
                else:
                    t = candidate
        if t is not None and rows is not None:
            if t.get("category") != NEGATIVE_CATEGORY:
                problems.append(f"拒绝类别不符（{t.get('category')!r} != {NEGATIVE_CATEGORY!r}）")
            designators = {str(e.get("designator")) for e in rows if e.get("designator")}
            if designators != {NEGATIVE_DESIGNATOR}:
                problems.append(f"拒绝器件不符（{sorted(designators)} != ['{NEGATIVE_DESIGNATOR}']）")
            rating_ev = [e for e in rows if e.get("check") == "rating"]
            if len(rating_ev) != 1 or len(rows) != 1:
                problems.append("缺少耐压证据（rating）")
            else:
                ev0 = rating_ev[0]
                if str(ev0.get("designator")) != NEGATIVE_DESIGNATOR:
                    problems.append(f"耐压证据器件不符（{ev0.get('designator')!r}）")
                before = ev0.get("before")
                after = ev0.get("after")
                if not isinstance(before, dict) or not isinstance(after, dict):
                    problems.append("耐压证据 before/after 类型非法（要求字典）")
                else:
                    try:
                        if float(ev0.get("thresholdV")) != 7.5:
                            problems.append(f"耐压阈值不符（{ev0.get('thresholdV')!r} != 7.5）")
                        if float(before.get("voltageRating")) != 6.3:
                            problems.append(f"修改前耐压证据不为 6.3V（{before.get('voltageRating')!r}）")
                        if float(after.get("voltageRating")) != 25.0:
                            problems.append(f"修改后耐压证据不为 25V（{after.get('voltageRating')!r}）")
                    except (TypeError, ValueError):
                        problems.append("耐压证据数值缺失或不可解析")
            if t.get("preconditionVerified") is not True:
                problems.append("负例前置证据未成立（准备步骤/器件不符）")
            if t.get("postconditionVerified") is not False:
                problems.append(f"负例后置状态异常（postconditionVerified={t.get('postconditionVerified')!r}）")
            if t.get("status") != "failed":
                problems.append(f"目标状态非 failed（{t.get('status')!r}）")
            unresolved = t.get("unresolved")
            if unresolved not in ([reason] for reason in NEGATIVE_REASONS):
                problems.append(f"拒绝原因未命中真实规则（unresolved={unresolved!r}）")
        if str(result.get("ratingAfter")) != NEGATIVE_EXPECTED_RATING:
            problems.append(f"未恢复原耐压（ratingAfter={result.get('ratingAfter')!r}）")
        if result.get("status") != "ROLLED_BACK":
            problems.append(f"事务终态非 ROLLED_BACK（{result.get('status')!r}）")
        if result.get("rollbackVerified") is not True:
            problems.append("回滚核验未通过")
        errors = result.get("errors")
        if not _expected_rejection(errors):
            problems.append(f"负例包含非预期执行错误：{errors!r}")
        return (not problems), problems
    if result.get("status") != "ROLLED_BACK":
        problems.append(f"事务终态非 ROLLED_BACK（{result.get('status')!r}）")
    if result.get("semanticRepairVerified") is not True:
        problems.append(f"语义修复未确认成功（{result.get('semanticRepairVerified')!r}）")
    if result.get("rollbackVerified") is not True:
        problems.append("回滚核验未通过")
    # errors 必须是列表且为空。null / 非空 / 非列表都不算「无执行错误」：
    # 真实 result_fields 直接透传事务 errors（列表），null 属结构异常。
    errors = result.get("errors")
    if not isinstance(errors, list):
        problems.append(f"执行错误字段类型非法（errors={errors!r}，要求列表）")
    elif errors:
        problems.append(f"存在执行错误：{errors!r}")
    # 05A 收尾：semanticTargets 是逐目标证据的唯一载体（位号/型号/网络、原负载、
    # 前后置断言都在 target 内），semanticRepairVerified 只是它的汇总。
    # 真实 result_fields 固定生成该键，故键缺失按证据不足处理，不再跳过。
    targets = result.get("semanticTargets")
    if not isinstance(targets, list) or not targets:
        problems.append("缺少语义目标证据（semanticTargets 缺失或为空）")
        targets = []
    elif len(targets) != 1:
        problems.append("缺少语义目标证据（semanticTargets 为空）")
    for t in targets:
        shape = _target_shape_problem(t)
        if shape:
            problems.append(shape)
            continue
        rows = _evidence_rows(t)
        if rows is None:
            problems.append("语义目标证据结构非法（evidence 非非空字典列表）")
            continue
        contract = BRIDGE_CONTRACT[kind]
        # unresolved 必须是空列表：真实生成器初始化为 list（semantic_verification.py:271）。
        # 空对象 {} 是真值但语义上不是「无未解决问题」，必须显式要求列表且为空。
        unresolved = t.get("unresolved")
        if not isinstance(unresolved, list):
            problems.append(f"未解决问题字段类型非法（unresolved={unresolved!r}，要求列表）")
        elif unresolved:
            problems.append(f"语义类别不符或存在未解决问题（unresolved={unresolved!r}）")
        if t.get("category") != contract["category"]:
            problems.append("语义类别不符或存在未解决问题")
        if t.get("status") != "passed":
            problems.append(f"语义目标未 passed（{t.get('status')!r}）")
        if t.get("preconditionVerified") is not True:
            problems.append("语义目标前置证据未成立（preconditionVerified 非 true）")
        if t.get("postconditionVerified") is not True:
            problems.append("语义目标后置证据未成立（postconditionVerified 非 true）")
        found = None
        for e in rows:
            if e.get("check") == "bridge_after":
                found = e.get("found") or {}
        if not found or not isinstance(found, dict):
            problems.append("语义目标缺少修改后桥接证据（bridge_after.found）")
        else:
            problems.extend(_bridge_identity_problems(found, contract))
        load_problem = _loads_problem(rows)
        if load_problem:
            problems.append(load_problem)
    return (not problems), problems


def main() -> int:
    ap = argparse.ArgumentParser(description="LCE-SpecGuard 演示入口")
    ap.add_argument("--offline", action="store_true", help="离线检查（不打开 EDA）")
    ap.add_argument("--real", choices=["pullup", "decoupling", "negative"], help="真实演示模式（新建一次性工程）")
    ap.add_argument("--name", default="tx_demo", help="工程名前缀（实际名含时间戳）")
    args = ap.parse_args()
    if args.offline:
        return run_offline()
    if not args.real:
        ap.print_help()
        return 2
    from lce_specguard import LcedaCli
    stamp = int(time.time())
    name = f"{args.name}_{args.real}_{stamp}"
    cli = None
    sess = None
    result = None
    failure = None
    # 预置「未尝试关闭」，即使 finally 里抛出 BaseException 也不会漏掉变量绑定
    close = {"attempted": False, "closed": None, "error": None}
    try:
        cli = LcedaCli()
        sess = cli.open_project("sandbox_demo")
        result = run_flow(args.real, cli, sess, name)
    except Exception as exc:  # noqa: BLE001 - 异常不得计作成功
        failure = f"{type(exc).__name__}: {exc}"
        print(f"[demo:{args.real}] 异常中止：{failure}")
    finally:
        close = close_session(cli, sess, args.real)
    # 关闭失败是独立维度：既不掩盖此前的失败，也不能被此前的成功掩盖。
    close_issue = close_problem(close)
    if failure is not None:
        if close_issue:
            print(f"[demo:{args.real}] 未达成预期：{failure}；{close_issue}")
        return 1
    try:
        ok, problems = evaluate_result(args.real, result)
    except (TypeError, ValueError, KeyError, AttributeError, IndexError) as exc:
        print(f"[demo:{args.real}] 回读格式异常：{exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False)[:1200])
    if close_issue:
        problems = [*problems, close_issue]
    if problems:
        print(f"[demo:{args.real}] 未达成预期：{'；'.join(problems)}")
    else:
        print(f"[demo:{args.real}] 达成预期")
    return 0 if (ok and not close_issue) else 1


if __name__ == "__main__":
    raise SystemExit(main())
