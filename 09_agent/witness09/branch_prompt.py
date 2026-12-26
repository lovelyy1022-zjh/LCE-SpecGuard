"""Strict text adapter for ideal, synthetic, two-domain repair questions."""
from pathlib import Path
import re
import sys

_SRC = str(Path(__file__).resolve().parents[2] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)
from lce_specguard.branch_checks import recommend, verify

_N = r"[0-9]{1,12}(?:\.[0-9]{1,12})?"
_START = "各元件理想，无公差，区间含端点。"
_BRANCHES = {
    "divider": (rf"(?P<supply>{_N} mV) 电源经 R 接到输出，输出经 (?P<lower>{_N} Ω) 接地，"
                "输出空载。考察输出电压（mV）", "mV", "lower"),
    "pullup": (rf"(?P<supply>{_N} mV) 电源经上拉 R 接到信号节点，仅有恒流负载从节点吸取 "
               rf"(?P<load>{_N} µA)。考察节点电压（mV）", "mV", "load"),
    "rc": (rf"理想阶跃电源经 R 接到节点，节点仅经 (?P<capacitor>{_N} nF) 电容接地。"
           "考察充电时间常数（µs）", "µs", "capacitor"),
}
_LIMITS = rf"，须在 \[(?P<lo>{_N}), (?P<hi>{_N})\] 内。"
_FORMAT = "仅返回 JSON 字段 answer，取值为"
_MISSING = (
    "此支路仅一处，原理图和 PCB 同时缺失 R，位置和两端已知。"
    "按候选集合判断满足指标的唯一可行值，零个或多个可行值均选保留。"
    + "、".join(rf"{k} 为 (?P<{k}>{_N} Ω)" for k in "ABC") + "。" + _FORMAT + "A、B、C、保留。")
_MULTI = (
    rf"此前 R 双端缺失且独立支路开路。修后两份文件一致，R 为 (?P<main>{_N} Ω)。"
    rf"独立支路现由 (?P<source>{_N} mV) 电源经 (?P<aux>{_N} Ω) 接地，"
    rf"要求支路电流在 \[(?P<amin>{_N}), (?P<amax>{_N})\] µA 内。"
    "两项指标都满足选通过，否则选残留。" + _FORMAT + "通过、残留。")


def evaluate(text: str):
    """Synthetic net identities only describe the endpoints asserted in the text."""
    if isinstance(text, str) and len(text) <= 2048:
        for kind, (pattern, unit, second) in _BRANCHES.items():
            for tail in (_MISSING, _MULTI):
                match = re.fullmatch(_START + pattern + _LIMITS + tail, text)
                if not match:
                    continue
                args = match.groupdict()
                spec = dict(kind=kind, unit=unit, nodes=["VIN", "OUT", "GND"],
                            range=[args["lo"], args["hi"]])
                spec[second] = args[second]
                if "supply" in args:
                    spec["supply"] = args["supply"]
                terminals = {"R": ["VIN", "OUT"], second: ["OUT", "GND"]}
                if "A" in args:
                    result = recommend(spec, terminals,
                                       [dict(id=k, resistance=args[k]) for k in "ABC"])
                    answer = result["recommendation"] or "保留"
                else:
                    aux = dict(kind="series", nodes=["AUX", "GND"], unit="µA",
                               supply=args["source"], range=[args["amin"], args["amax"]])
                    result = verify({"main":spec, "aux":aux}, [
                        dict(id="main", resistance=args["main"], connections=terminals),
                        dict(id="aux", resistance=args["aux"], connections={"R":["AUX","GND"]})])
                    answer = "通过" if result["pass"] else "残留"
                if result["status"] != "resolved":
                    answer = None
                return dict(answer=answer, status=result["status"], checks=result["checks"])
    reason = "unsupported or incomplete prompt"
    return dict(answer=None, status="unknown", reason=reason, checks=[
        {"branch": "input", "value": None, "unit": None, "range": None,
         "pass": None, "status": "unknown", "reason": reason}])
