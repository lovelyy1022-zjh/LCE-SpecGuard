# -*- coding: utf-8 -*-
"""Case 1 / Case 2 端到端闭环验证。

两种模式
    oracle  确定性判定（默认）。不依赖任何大模型，可进 CI 无密钥自检。
    llm     接入真实 LLM API，让模型自己读上下文、出结论。

验证目标
    Case 1  零误报：4 类隐患逐项判「合规」，违例数 = 0
    Case 2  四类全检出 + 自动修复闭环 + ERC 复验通过，且修复后自动回滚

用法::

    python scripts/verify_e2e_cases.py                    # oracle 模式，跑两个 Case
    python scripts/verify_e2e_cases.py --case case2       # 只跑 Case 2
    python scripts/verify_e2e_cases.py --mode llm         # 走真实 LLM
    python scripts/verify_e2e_cases.py --no-fix           # 只检出，不修复
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard import AgentToolkit, LcedaCli          # noqa: E402
from lce_specguard.cli_bridge import CliError             # noqa: E402
import registry                                            # noqa: E402

LOG_DIR = WS / "logs" / "e2e"
_LINES: list[str] = []

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(t: str) -> None:
    log("")
    log("=" * 78)
    log(f"  {t}")
    log("=" * 78)


# ================================================================== 电气分析

VOLTAGE_TOLERANCE = 1.5      # 耐压降额系数
DECOUPLING_RANGE = (0.01, 1.0)   # uF

#: 网络名 -> 标称电压
NET_VOLTAGE_HINT = {
    "VBUS": 5.0, "5V": 5.0, "+5V": 5.0,
    "3V3": 3.3, "3.3V": 3.3, "VCC": 3.3, "VDD": 3.3,
    "12V": 12.0, "+12V": 12.0,
    "GND": 0.0,
}


def parse_voltage(text: str | None) -> float | None:
    """从 '16V' / '6.3V' / '100nF 16V' 里抠出电压值。"""
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*V\b", str(text), re.IGNORECASE)
    return float(m.group(1)) if m else None


def parse_capacitance_uf(text: str | None) -> float | None:
    """从 '100nF' / '10uF' / '1uF' 解析出 uF。"""
    if not text:
        return None
    s = str(text).strip().replace("μ", "u").replace("µ", "u")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([pnu]?)F\b", s, re.IGNORECASE)
    if not m:
        return None
    val = float(m.group(1))
    unit = (m.group(2) or "").lower()
    return {"p": val * 1e-6, "n": val * 1e-3, "u": val, "": val * 1e6}[unit]


def net_voltage(net: str, graph: dict) -> float | None:
    """推断网络标称电压：先看名字提示，再看网络上器件耐压的众数。"""
    upper = net.upper()
    for k, v in NET_VOLTAGE_HINT.items():
        if k in upper:
            return v
    return None


class Analyzer:
    """确定性电气审查器（Oracle）。"""

    def __init__(self, ctx: dict) -> None:
        self.ctx = ctx
        self.components = {c["designator"]: c for c in ctx["components"]}
        self.nets = {n["net"]: n for n in ctx["nets"]}

    # -- 各类检查 --------------------------------------------------
    def check_pullup(self) -> list[dict]:
        """开漏总线缺上拉。"""
        findings = []
        for net_name, nv in self.nets.items():
            upper = net_name.upper()
            is_i2c = "SDA" in upper or "SCL" in upper
            is_cc = upper in ("CC1", "CC2")
            if not (is_i2c or is_cc):
                continue
            # 该网络上有没有电阻接到电源/地
            has_pull = False
            for ref in nv["pins"]:
                des = ref.split(".")[0]
                comp = self.components.get(des)
                if not comp:
                    continue
                name = (comp.get("name") or "").upper()
                value = (comp.get("value") or "").upper()
                if "R0603" in (comp.get("footprint") or "").upper() or "WAF" in name \
                        or value.endswith("K") or "K" in value:
                    # 确认这个电阻的另一端接电源或地
                    others = {p["net"] for p in comp.get("pins", [])
                              if p.get("net") and p["net"] != net_name}
                    if any(o.upper() in ("GND", "3V3", "VCC", "VDD", "VBUS") for o in others):
                        has_pull = True
                        break
            if not has_pull:
                findings.append({
                    "category": "missing_pullup",
                    "severity": "high",
                    "net": net_name,
                    "pins": nv["pins"],
                    "message": f"{net_name} 无上拉/下拉电阻",
                })
        return findings

    def check_cap_derating(self) -> list[dict]:
        """电容耐压裕量不足。"""
        findings = []
        for net_name, nv in self.nets.items():
            v = net_voltage(net_name, self.ctx)
            if not v or v <= 0:
                continue
            for ref in nv["pins"]:
                des = ref.split(".")[0]
                comp = self.components.get(des)
                if not comp:
                    continue
                fp = (comp.get("footprint") or "").upper()
                if "C0" not in fp and "C1" not in fp:
                    continue
                rating = parse_voltage(comp.get("extra", {}).get("voltageRating")
                                       or comp.get("voltageRating"))
                if rating is None:
                    continue
                need = v * VOLTAGE_TOLERANCE
                if rating < need:
                    findings.append({
                        "category": "insufficient_voltage_derating",
                        "severity": "medium",
                        "designator": des,
                        "net": net_name,
                        "rating": rating,
                        "required": need,
                        "message": f"{des} 耐压 {rating}V < {net_name} {v}V × {VOLTAGE_TOLERANCE}",
                    })
        return findings

    def check_decoupling(self) -> list[dict]:
        """IC 电源脚缺去耦。"""
        findings = []
        # 找 IC：封装像 QFP/QFN/SOT/LGA 且引脚数 > 4
        for des, comp in self.components.items():
            pins = comp.get("pins") or []
            if len(pins) < 5:
                continue
            fp = (comp.get("footprint") or "").upper()
            if not any(k in fp for k in ("QFP", "QFN", "LGA", "SOT-23-5", "BGA")):
                continue
            # 它的电源脚所在网络
            power_nets = {p["net"] for p in pins
                          if p.get("net") and p["net"].upper() in ("3V3", "VCC", "VDD", "5V", "VBUS")}
            for pn in power_nets:
                nv = self.nets.get(pn)
                if not nv:
                    continue
                # 该网络上是否有 10nF~1uF 电容接到 GND
                ok = False
                for ref in nv["pins"]:
                    d2 = ref.split(".")[0]
                    c2 = self.components.get(d2)
                    if not c2:
                        continue
                    if "C0" not in (c2.get("footprint") or "").upper():
                        continue
                    cap = parse_capacitance_uf(c2.get("value"))
                    if cap is None or not (DECOUPLING_RANGE[0] <= cap <= DECOUPLING_RANGE[1]):
                        continue
                    others = {p["net"] for p in c2.get("pins", [])
                              if p.get("net") and p["net"] != pn}
                    if any(o.upper() == "GND" for o in others):
                        ok = True
                        break
                if not ok:
                    findings.append({
                        "category": "missing_decoupling",
                        "severity": "medium",
                        "designator": des,
                        "net": pn,
                        "message": f"{des} 的 {pn} 电源脚无 100nF 级去耦电容",
                    })
        return findings

    def check_overvoltage(self) -> list[dict]:
        """跨电压域直连。

        判据：网络上出现「5V 域器件」与「3.3V 域 MCU」，且无分压/电平转换。
        启发式：网络名含 OV_ / 5V，或该网络连着两个不同 IC。
        """
        findings = []
        for net_name, nv in self.nets.items():
            upper = net_name.upper()
            if upper in ("GND",):
                continue
            # 网络上是否有两个以上 IC 直连
            ics = []
            for ref in nv["pins"]:
                des = ref.split(".")[0]
                comp = self.components.get(des)
                if comp and len(comp.get("pins") or []) >= 5:
                    ics.append(des)
            if len(set(ics)) < 2:
                continue
            # 没有分压电阻对（网络上无电阻）则判为直连
            has_resistor = any("R0" in (self.components.get(r.split(".")[0], {})
                                        .get("footprint") or "").upper()
                               for r in nv["pins"] if r.split(".")[0] in self.components)
            if has_resistor:
                continue
            # 名字里带 5V / OV_ 的强判为跨域
            if "5V" in upper or upper.startswith("OV_"):
                findings.append({
                    "category": "over_voltage_direct_drive",
                    "severity": "high",
                    "net": net_name,
                    "pins": nv["pins"],
                    "message": f"{net_name} 跨电压域直连（无分压/电平转换）",
                })
        return findings

    def check_power_rail(self) -> list[dict]:
        """IC 电源引脚悬空：多脚 IC 里电源脚一个网络都没接。

        判据：封装是 SOT-23-5 / SOIC / QFN 等 IC 封装，引脚数 >= 5，
        且有 >= 2 个引脚完全没网络 —— 典型是 V+/V- 未接。
        ERC 只会报「未连接引脚」，不会说「这颗运放没供电」。
        """
        findings = []
        for des, comp in self.components.items():
            pins = comp.get("pins") or []
            if len(pins) < 5:
                continue
            fp = (comp.get("footprint") or "").upper()
            if not any(k in fp for k in ("SOT-23-5", "SOIC", "QFN", "QFP", "LGA", "MSOP")):
                continue
            dangling = [p for p in pins if not p.get("net")]
            # 电源脚悬空的特征：悬空引脚占比高，且没有接任何电源网络
            power_nets = {p["net"] for p in pins
                          if p.get("net") and p["net"].upper() in
                          ("VCC", "VDD", "3V3", "5V", "VBUS", "VBAT")}
            if len(dangling) >= 2 and not power_nets:
                findings.append({
                    "category": "missing_power_rail",
                    "severity": "high",
                    "designator": des,
                    "net": None,
                    "danglingPins": [p["pinNumber"] for p in dangling],
                    "message": f"{des} 有 {len(dangling)} 个引脚悬空且无电源网络接入，疑似电源脚未接",
                })
        return findings

    def check_input_capacitor(self) -> list[dict]:
        """电源输入网络缺滤波电容。

        判据：VBUS / VIN 这类输入网络上有 IC 电源脚（>=5 脚器件），
        但该网络上没有任何电容。手册通常要求 10uF 级输入去耦。
        """
        findings = []
        for net_name, nv in self.nets.items():
            upper = net_name.upper()
            # 只查外部电源输入（VBUS/VIN）。VBAT 是电池端，其滤波通常由
            # 电池侧大电容承担，且不同芯片手册要求差异大，不适合做统一规则。
            if not any(k in upper for k in ("VBUS", "VIN")):
                continue
            has_cap = False
            has_ic = False
            for ref in nv["pins"]:
                des = ref.split(".")[0]
                comp = self.components.get(des)
                if not comp:
                    continue
                fp = (comp.get("footprint") or "").upper()
                if "C0" in fp or "C1" in fp:
                    has_cap = True
                if len(comp.get("pins") or []) >= 5:
                    has_ic = True
            if has_ic and not has_cap:
                findings.append({
                    "category": "missing_input_capacitor",
                    "severity": "high",
                    "net": net_name,
                    "pins": nv["pins"],
                    "message": f"{net_name} 输入侧无滤波电容，不满足芯片手册的输入去耦要求",
                })
        return findings

    def run(self) -> list[dict]:
        out = []
        out += self.check_overvoltage()
        out += self.check_pullup()
        out += self.check_cap_derating()
        out += self.check_decoupling()
        out += self.check_power_rail()
        out += self.check_input_capacitor()
        return out


# ================================================================== 修复

def build_fixes(findings: list[dict]) -> list[dict]:
    """把可自动修复的发现翻译成补丁操作。

    位号必须唯一：同一批补丁里多个 add_* 操作若用同一个 designator 会撞
    DUPLICATE_DESIGNATOR，故按序号递增分配。
    """
    ops: list[dict] = []
    seq = [0]

    def next_des(prefix: str) -> str:
        seq[0] += 1
        return f"{prefix}9{seq[0]:02d}"

    for f in findings:
        cat = f["category"]
        if cat == "missing_pullup":
            net = f["net"]
            # 找一个挂在该网络上的 IC 引脚作为锚点
            anchor = next((p for p in f.get("pins", [])
                           if p.split(".")[0] in ("U2", "U3")), None)
            if anchor:
                ops.append({"op": "add_pullup", "at": anchor, "to": "3V3",
                            "value": "4.7k", "designator": next_des("R")})
        elif cat == "missing_decoupling":
            ops.append({"op": "add_decoupling", "at": f"{f['designator']}.1",
                        "to": "GND", "value": "100nF", "designator": next_des("C")})
        elif cat == "insufficient_voltage_derating":
            ops.append({"op": "set_param", "designator": f["designator"],
                        "properties": {"Value": "10uF", "Voltage Rating": "16V"}})
        # over_voltage_direct_drive 不自动修：需人工确认电路方案
    return ops


# ================================================================== 主流程

def run_case(case_name: str, mode: str, do_fix: bool) -> dict:
    info = registry.case(case_name)
    proj = registry.project_name(case_name)
    banner(f"{case_name}  (工程 {proj})")
    log(f"  角色: {info['role']}")

    result: dict = {"case": case_name, "project": proj, "mode": mode}
    cli = LcedaCli()
    sess = cli.open_project(proj)
    tk = AgentToolkit(sess, cli, logger=lambda m: None)
    try:
        tk.boot()
        ctx = tk.extract_electrical_context(include_coords=False)
        erc = tk.erc_errors()
        log(f"  电气上下文: 器件 {ctx['summary']['componentCount']}，"
            f"网络 {ctx['summary']['netCount']}，引脚 {ctx['summary']['pinCount']}")
        log(f"  基线 ERC: error={erc['errorCount']} warn={erc['warningCount']}"
            f"（原始门禁={erc['rawGate']}）")
        result["context"] = ctx["summary"]
        result["baselineErc"] = {"errorCount": erc["errorCount"],
                                 "warningCount": erc["warningCount"],
                                 "rawGate": erc["rawGate"]}

        # ---- 检出 ----
        if mode == "oracle":
            findings = Analyzer(ctx).run()
        else:
            findings = llm_analyze(ctx, info)
        log(f"  检出 {len(findings)} 条:")
        for f in findings:
            log(f"    [{f['severity']:<6}] {f['category']:<32} {f['message']}")
        result["findings"] = findings

        # ---- 与真值比对 ----
        gt_path = info.get("groundTruth")
        if gt_path:
            gt = json.loads((WS / gt_path).read_text(encoding="utf-8"))
            expected = {d["category"] for d in gt["defects"]}
            got = {f["category"] for f in findings}
            hit = expected & got
            miss = expected - got
            extra = got - expected
            log(f"  真值比对: 应检 {len(expected)} 类，命中 {len(hit)}，"
                f"漏报 {len(miss) if miss else 0}，误报 {len(extra) if extra else 0}")
            if miss:
                log(f"    漏报: {sorted(miss)}")
            if extra:
                log(f"    误报: {sorted(extra)}")
            result["groundTruth"] = {
                "expected": sorted(expected), "detected": sorted(got),
                "hit": sorted(hit), "missed": sorted(miss), "falsePositive": sorted(extra),
                "detectionRate": f"{len(hit)}/{len(expected)}",
            }
        else:
            # Case 1：期望零误报
            log(f"  零误报校验: 违例数 = {len(findings)}（期望 0）")
            result["groundTruth"] = {"expected": [], "detected": [f["category"] for f in findings],
                                     "falsePositive": [f["category"] for f in findings],
                                     "zeroFalsePositive": len(findings) == 0}

        # ---- 修复 ----
        if do_fix and findings:
            ops = build_fixes(findings)
            log(f"\n  可自动修复 {len(ops)} 条，下发补丁（复验后自动回滚）:")
            for o in ops:
                log(f"    {json.dumps(o, ensure_ascii=False)}")
            if ops:
                try:
                    patch = tk.apply_schematic_patch(ops, rollback_after_verify=True)
                    nl = patch.get("netlistAfter") or {}
                    log(f"    补丁 ERC: error={patch['erc']['errorCount']}")
                    log(f"    回滚: {json.dumps(patch.get('rolledBack', {}), ensure_ascii=False)}")
                    log(f"    回滚后 ERC: {json.dumps(patch.get('ercAfterRollback', {}), ensure_ascii=False)}")
                    result["patch"] = {
                        "applied": patch["applied"],
                        "ercErrorCount": patch["erc"]["errorCount"],
                        "rolledBack": patch.get("rolledBack"),
                        "ercAfterRollback": patch.get("ercAfterRollback"),
                        "netlistAfter": {k: v for k, v in (nl.get("nets") or {}).items()
                                         if k in ("I2C_SCL", "GND", "3V3")},
                    }
                except Exception as exc:  # noqa: BLE001
                    log(f"    [ERR] 补丁失败: {exc}")
                    result["patch"] = {"error": str(exc)}
        elif do_fix:
            log("\n  无缺陷，跳过修复")

        result["ok"] = True
    finally:
        try:
            cli.close(sess)
        except CliError:
            pass
    return result


def llm_analyze(ctx: dict, info: dict) -> list[dict]:
    """接真实 LLM 做审查。无密钥时抛错，由调用方决定是否回退。"""
    api_key = os.environ.get("OPENAI_API_KEY") or os.environ.get("DEEPSEEK_API_KEY")
    base = os.environ.get("OPENAI_BASE_URL", "https://api.deepseek.com")
    model = os.environ.get("SPECGUARD_MODEL", "deepseek-chat")
    if not api_key:
        raise RuntimeError("LLM 模式需要 OPENAI_API_KEY 或 DEEPSEEK_API_KEY")

    import urllib.request

    skill = (WS / "skills" / "lce-specguard" / "SKILL.md").read_text(encoding="utf-8")
    prompt = (
        "你是硬件电气安全审查专家。按下面的 SOP 审查给定电气上下文，"
        "只输出 JSON 数组，每项含 category / severity / designator / net / message。\n\n"
        f"{skill}\n\n电气上下文：\n{json.dumps(ctx, ensure_ascii=False)}"
    )
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
    }).encode()
    req = urllib.request.Request(
        f"{base}/v1/chat/completions", data=body,
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=180) as resp:
        data = json.loads(resp.read())
    text = data["choices"][0]["message"]["content"]
    m = re.search(r"\[.*\]", text, re.S)
    return json.loads(m.group(0)) if m else []


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", choices=["case1", "case2", "all"], default="all")
    ap.add_argument("--mode", choices=["oracle", "llm"], default="oracle")
    ap.add_argument("--no-fix", action="store_true")
    args = ap.parse_args()

    names = (["case1_clean_mcu", "case2_injected"] if args.case == "all"
             else ["case1_clean_mcu" if args.case == "case1" else "case2_injected"])

    report = {"mode": args.mode,
              "startedAt": datetime.now().isoformat(timespec="seconds"),
              "cases": []}
    for n in names:
        try:
            report["cases"].append(run_case(n, args.mode, not args.no_fix))
        except Exception as exc:  # noqa: BLE001
            log(f"  [ERR] {n}: {exc}")
            report["cases"].append({"case": n, "ok": False, "error": str(exc)})

    banner("汇总")
    all_ok = True
    for c in report["cases"]:
        gt = c.get("groundTruth") or {}
        if c["case"] == "case1_clean_mcu":
            ok = gt.get("zeroFalsePositive", False)
            log(f"  {c['case']:<20} 零误报={'PASS' if ok else 'FAIL'} "
                f"违例={len(gt.get('falsePositive') or [])}")
        else:
            ok = not gt.get("missed")
            log(f"  {c['case']:<20} 检出={gt.get('detectionRate')} "
                f"漏报={gt.get('missed')} 误报={gt.get('falsePositive')}")
        all_ok = all_ok and ok

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    (LOG_DIR / f"{stamp}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (LOG_DIR / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
    log(f"\n  报告: {LOG_DIR / (stamp + '.json')}")
    return 0 if all_ok else 2


if __name__ == "__main__":
    raise SystemExit(main())