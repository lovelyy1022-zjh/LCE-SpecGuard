# -*- coding: utf-8 -*-
"""多模型兼容性评测 Harness。

设计原则
    同一份 LCE-SpecGuard 代码 + 同一套 SKILL.md + 同一组测试样例（Case 1/2/3），
    只替换「推理引擎」这一层。所有模型看到完全一致的输入，输出走完全一致的协议。

    绝不伪造数据：未配置密钥的厂商一律标记「待测（未配置密钥）」。

协议适配器
    oracle    确定性规则引擎，不依赖大模型，作为基准线与 CI 自检
    openai    OpenAI 兼容协议（DeepSeek / Qwen / GLM / Kimi / Doubao / SiliconFlow ...）
    anthropic Anthropic 原生 Messages API
    gemini    Google Generative Language API

用法::

    python scripts/benchmark_models.py                     # 全部已配置厂商
    python scripts/benchmark_models.py --providers oracle  # 只跑基准
    python scripts/benchmark_models.py --providers oracle,deepseek
    python scripts/benchmark_models.py --cases case1,case2
    python scripts/benchmark_models.py --no-write-docs     # 只出报告不改文档
    python scripts/benchmark_models.py --allow-unvalidated-dataset  # 显式允许对未审计基准做诊断运行
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

WS = Path(__file__).resolve().parent.parent
FROZEN_ROOT = WS.parent / "frozen"
for p in (WS / "src", WS / "tests" / "cases"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from lce_specguard import AgentToolkit, LcedaCli          # noqa: E402
from lce_specguard.cli_bridge import CliError             # noqa: E402
import registry                                            # noqa: E402

CONFIG = WS / "configs" / "models_benchmark.json"
LOG_ROOT = WS / "logs" / "benchmark"
DOCS_MATRIX = WS / "docs" / "model_compatibility_matrix.md"
README = WS / "README.md"

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

_LINES: list[str] = []


def log(msg: str = "") -> None:
    print(msg, flush=True)
    _LINES.append(msg)


def banner(t: str) -> None:
    log("")
    log("=" * 78)
    log(f"  {t}")
    log("=" * 78)


# ================================================================== 密钥加载

def load_env() -> None:
    """从 .env 读取密钥到 os.environ（不覆盖已存在的）。"""
    env_file = WS / ".env"
    if not env_file.exists():
        return
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, _, v = line.partition("=")
        k = k.strip()
        v = v.split("#")[0].strip().strip('"').strip("'")
        if k and v and not os.environ.get(k):
            os.environ[k] = v


def has_key(prov: dict) -> bool:
    if prov.get("envKeyOptional"):
        return True
    return bool(os.environ.get(prov.get("envKey", "")))


# ================================================================== 统一 Prompt

def build_prompt(ctx: dict, skill_text: str, case_name: str) -> str:
    """所有模型面对完全一致的输入与指令。"""
    ctx_json = json.dumps(ctx, ensure_ascii=False, indent=1)
    nc_text = nc_rules_prompt_text()
    return f"""你是资深硬件电气安全审查专家。请严格按下面的 SOP 审查给定电路的电气上下文。

{skill_text}

---

## 待审查电路

用例：{case_name}

电气上下文（由 extract_electrical_context 生成的压缩拓扑）：

@@@json
{ctx_json}
@@@

{nc_text}

---

## 输出要求

只输出一个 JSON 对象，不要任何解释文字、不要 markdown 代码围栏。格式：

{{
  "findings": [
    {{
      "category": "类别标识，从下列取值：over_voltage_direct_drive | missing_pullup | insufficient_voltage_derating | missing_decoupling | missing_power_rail | missing_input_capacitor | unconnected_pins | protection_sense_review | overvoltage_protection_review | charge_current_review | oscillator_timing_review | other",
      "severity": "high | medium | low",
      "designator": "涉及位号，无则 null",
      "pin": "涉及引脚号，无则 null",
      "net": "涉及网络名，无则 null",
      "message": "一句话说明问题与依据"
    }}
  ],
  "patches": [
    {{"op": "add_pullup | add_decoupling | set_param", "...": "按 SOP 第 3 步的参数格式"}}
  ]
}}

规则：
1. 只报真实存在的问题或必须结合手册阈值才能确认的风险项。已确认合规的项不要报，误报会扣分。每条 finding 的 message 必须写明证据：核对过的网络成员、已有器件位号、或阈值算式（如 3.3×1.5=4.95V），没有证据链的结论不要报。枚举核对过程、已确认合规、已确认属于 NC 设计取舍的观察，一律不要放进 findings。
2. 无法自动修复的问题（如电源脚悬空需人工定方案）放进 findings，但不要放进 patches。
3. 对复杂真实电路，若某项仅凭拓扑无法确认、必须核对手册参数或做计算（如充电电流、保护阈值、振荡频率），也应以低/中风险待核对项列入 findings，并写明需要核对的量与依据。
4. findings 可以为空数组（表示未发现缺陷）。
"""


# ================================================================== 适配器

class ProviderError(RuntimeError):
    pass


class _SkipWrite(Exception):
    """闸门整体拒绝时用于跳出写路径（已写入 case_rec["patch"]，无需再报错）。"""


def call_openai(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    base = prov["apiBase"].rstrip("/")
    if base.endswith("/v1"):
        url = base + "/chat/completions"
    else:
        url = base + "/v1/chat/completions"
    body = json.dumps({
        "model": prov["model"],
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0,
        "max_tokens": max_tokens,
    }).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {key}",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return data["choices"][0]["message"]["content"]


def call_anthropic(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    body = json.dumps({
        "model": prov["model"],
        "max_tokens": max_tokens,
        "temperature": 0,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        prov["apiBase"].rstrip("/") + "/v1/messages", data=body, headers={
            "Content-Type": "application/json",
            "x-api-key": key,
            "anthropic-version": "2023-06-01",
        })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    return "".join(b.get("text", "") for b in data.get("content", []))


def call_gemini(prov: dict, prompt: str, timeout: int, max_tokens: int) -> str:
    key = os.environ.get(prov["envKey"], "")
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0, "maxOutputTokens": max_tokens},
    }).encode()
    url = (prov["apiBase"].rstrip("/") + "/v1beta/models/"
           + prov["model"] + ":generateContent?key=" + key)
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read())
    cands = data.get("candidates") or []
    if not cands:
        raise ProviderError("Gemini 无候选: " + json.dumps(data)[:200])
    return "".join(p.get("text", "") for p in cands[0]["content"]["parts"])


ADAPTERS = {
    "openai": call_openai,
    "anthropic": call_anthropic,
    "gemini": call_gemini,
}


def extract_json(text: str) -> dict:
    """从模型输出里抠出 JSON 对象（容忍代码围栏、前后废话与输出截断）。

    模型在复杂板上可能输出几十条 findings，超过 maxTokens 会在半路截断。
    抢救策略：从最后一个完整对象边界往回试补齐括号，能救回多少算多少，
    但救回的必须是合法 JSON 且含 findings 键，否则仍抛错（不伪造结果）。
    """
    t = text.strip()
    t = re.sub(r"^@@@(?:json)?\s*", "", t)
    t = re.sub(r"\s*@@@$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{.*\}", t, re.S)
    if m:
        try:
            return json.loads(m.group(0))
        except json.JSONDecodeError:
            pass

    def _try_close(s: str):
        stack = []
        in_str = False
        esc = False
        for ch in s:
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == chr(34):
                    in_str = False
            else:
                if ch == chr(34):
                    in_str = True
                elif ch == "{":
                    stack.append("}")
                elif ch == "[":
                    stack.append("]")
                elif ch in "}]":
                    if stack and stack[-1] == ch:
                        stack.pop()
                    else:
                        return None
        if in_str:
            return None
        return s + "".join(reversed(stack))

    ends = [i for i, ch in enumerate(t) if ch == "}"]
    for i in reversed(ends[-60:]):
        closed = _try_close(t[: i + 1])
        if not closed:
            continue
        try:
            obj = json.loads(closed)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and "findings" in obj:
            obj["_truncatedSalvage"] = True
            return obj
    raise ProviderError("无法解析模型输出为 JSON: " + text[:300])


# ================================================================== Oracle 引擎

sys.path.insert(0, str(WS / "scripts"))
from verify_e2e_cases import Analyzer, build_fixes   # noqa: E402


def run_oracle(ctx: dict, case_name: str) -> dict:
    findings = Analyzer(ctx).run()
    return {"findings": findings, "patches": build_fixes(findings)}


# ================================================================== 评分
# 任务书 02：结构化评分（禁止整条 JSON 子串搜索）
# - 类别只认 finding.category 字段（规范名 + 有限显式别名）
# - 网络认 finding.net 字段；net 缺省时才用 message 中的网络 token 作证据
# - 定位认 (designator,pin) 结构化字段、message 中的位号/引脚引用、Oracle 的 pins 列表
# - 命中分三层：类别命中 / 网络命中 / 定位命中；同一缺陷重复报告只计一次命中
# - 未标注额外报告进 pendingVerification（待核实），不自动全判误报
# - NC 分类与模型提示共用同一份 tests/cases/nc_rules.json
SCORER_VERSION = "2.0.0"
NC_RULES_PATH = WS / "tests" / "cases" / "nc_rules.json"
_nc_cache: dict = {}

CATEGORY_ALIASES = {
    "over_voltage_direct_drive": ["over_voltage_direct_drive", "overvoltage_direct_drive", "over_voltage", "cross_voltage_direct"],
    "missing_pullup": ["missing_pullup", "missing_pull_up", "no_pullup"],
    "insufficient_voltage_derating": ["insufficient_voltage_derating", "voltage_derating", "cap_voltage_rating", "underrated_capacitor"],
    "missing_decoupling": ["missing_decoupling", "decoupling_missing", "missing_bypass"],
    "missing_power_rail": ["missing_power_rail"],
    "missing_input_capacitor": ["missing_input_capacitor", "missing_input_bypass", "input_bypass_missing"],
    "unconnected_pins": ["unconnected_pins", "unconnected_pin", "dangling_pin"],
}


def load_nc_rules(path=None) -> dict:
    p = Path(path) if path else NC_RULES_PATH
    key = str(p)
    if key not in _nc_cache:
        _nc_cache[key] = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"allowedNc": [], "neverNcPinNamePatterns": []}
    return _nc_cache[key]


def nc_rules_prompt_text() -> str:
    """把共享 NC 判据以紧凑形式注入模型提示（与评分器同一数据源，不含缺陷答案）。"""
    rules = load_nc_rules()
    never = [e.get("pattern") for e in rules.get("neverNcPinNamePatterns", [])]
    allowed = rules.get("allowedNc", [])
    by_des: dict[str, list[str]] = {}
    for e in allowed:
        by_des.setdefault(e.get("designator", "?"), []).append(f"{e.get('pinNumber')}:{e.get('pinName')}({e.get('reasonCode')})")
    lines = ["## 未连接引脚（NC）判据（共享规则，与评分口径一致）",
             "- 以下引脚名模式一律不得当作普通 NC，悬空必须在 findings 报告：" + "、".join(never),
             "- 以下位号引脚允许不连接（逐脚理由见规则文件逻辑：未用GPIO/USB数据脚/屏蔽脚/未用晶振/CMOS未用输出/内部弱上拉配置脚）："]
    for des in sorted(by_des):
        lines.append(f"  - {des}: " + "、".join(by_des[des]))
    lines.append("- 清单外引脚不要仅因 net 为空就默认安全或默认缺陷；写明该引脚手册要求与缺失证据。")
    return "\n".join(lines)


def _norm(v) -> str:
    return str(v or "").strip()


def category_hit(finding: dict, target_cat: str) -> bool:
    """只看 category 字段本身（规范名+有限别名），不做全文搜索。"""
    allowed = {a.lower() for a in CATEGORY_ALIASES.get(target_cat, [target_cat])}
    return _norm(finding.get("category")).lower() in allowed


def _evidence(finding: dict, known_nets=()) -> dict:
    msg = _norm(finding.get("message"))
    msg_u = msg.upper()
    des_tokens = set(re.findall(r"\b([A-Z]{1,3}\d{1,3})\b", msg_u))
    pinrefs = {(d, str(p)) for d, p in re.findall(r"\b([A-Z]{1,3}\d{1,3})\.(\d+|[A-Z][A-Z0-9]*)\b", msg_u)}
    net_tokens = set()
    for n in known_nets:
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(str(n).upper()) + r"(?![A-Za-z0-9_])", msg_u):
            net_tokens.add(str(n).upper())
    pins_list = set()
    for ref in finding.get("pins") or []:
        m = re.fullmatch(r"([A-Za-z]{1,3}\d{1,3})\.(.+)", str(ref).strip())
        if m:
            pins_list.add((m.group(1).upper(), str(m.group(2))))
    return {
        "category": _norm(finding.get("category")),
        "designator": _norm(finding.get("designator")).upper() or None,
        "pin": (str(finding.get("pin")) if finding.get("pin") is not None else None),
        "net": (_norm(finding.get("net")).upper() or None),
        "message": msg,
        "des_tokens": des_tokens,
        "pinrefs": pinrefs | pins_list,
        "net_tokens": net_tokens,
    }


def _net_ok(ev: dict, expected_nets) -> bool:
    exp = {str(n).upper() for n in expected_nets}
    if ev["net"]:
        return ev["net"] in exp
    return bool(exp & ev["net_tokens"])


def _loc_ok(ev: dict, loc: dict) -> bool:
    kind = (loc or {}).get("kind", "designators")
    des = ev["designator"]
    pin = ev["pin"]
    if kind == "pairs":
        for d, p in loc.get("pairs", []):
            if des == d and (pin is None or str(pin) == str(p)):
                return True
            if (d, str(p)) in ev["pinrefs"]:
                return True
        return False
    if kind == "network":
        if des is None:
            return bool(loc.get("allowNetOnly", True))
        return des in {str(d).upper() for d in loc.get("designators", [])}
    # designators
    targets = {str(d).upper() for d in loc.get("designators", [])}
    if des and des in targets:
        return True
    if targets & {d for d, _ in ev["pinrefs"]}:
        return True
    if targets & ev["des_tokens"]:
        return True
    if des is None and not ev["pinrefs"]:
        return bool(loc.get("allowNetOnly", False))
    return False


def classify_nc(finding: dict, ctx: dict | None) -> str:
    """NC 分类：allowed_nc / required_pin / contradicted / unknown。"""
    rules = load_nc_rules()
    ev = _evidence(finding)
    des, pin = ev["designator"], ev["pin"]
    if des is None and ev["pinrefs"]:
        des, pin = sorted(ev["pinrefs"])[0]
    pin_name = None
    ctx_net = "__missing__"
    if ctx and des and pin is not None:
        for comp in ctx.get("components") or []:
            if comp.get("designator") != des:
                continue
            for p in comp.get("pins") or []:
                if str(p.get("pinNumber")) == str(pin):
                    pin_name = str(p.get("pinName") or "")
                    ctx_net = p.get("net")
    if ctx_net not in (None, "__missing__"):
        return "contradicted"  # 被报引脚在回读上下文中实际已连接，证据与结论矛盾
    if des and pin is not None:
        for e in rules.get("allowedNc", []):
            if e.get("designator") == des and str(e.get("pinNumber")) == str(pin):
                return "allowed_nc"
    # 先查允许清单（上方），再查禁止模式：NRST 等特例脚已在清单内并注明理由
    if pin_name:
        for e in rules.get("neverNcPinNamePatterns", []):
            if re.fullmatch(e.get("pattern", ""), pin_name.upper() or pin_name):
                return "required_pin"
        if re.fullmatch(r"VDD.*|VSS.*|VBAT|VDDA|VSSA|VDDIO|GND.*|VIN|VOUT.*|ADJ.*|VBUS|CC[12]|CSB|SDO|BOOT0|VCC", pin_name, re.I):
            return "required_pin"
    return "unknown"


def _match_spec_for_defect(d: dict) -> dict:
    m = d.get("match")
    if m:
        return m
    return {"categories": [d["category"]], "aliases": [], "nets": [d.get("expectedNet")],
            "location": {"kind": "designators", "designators": [], "allowNetOnly": True}}


def _cat_ok(ev: dict, spec: dict) -> bool:
    allowed = {str(c).lower() for c in spec.get("categories", [])} | {str(c).lower() for c in spec.get("aliases", [])}
    return ev["category"].lower() in allowed


def _semantic_match(point: dict, finding: dict) -> bool:
    """定性要点匹配：只在 category/message/designator/net/pin 结构化字段范围内找锚点。"""
    ev = _evidence(finding)
    text = " ".join(str(finding.get(k) or "") for k in ("category", "designator", "pin", "net", "message")).lower()
    sm = point.get("semanticMatch") or {}
    if any(phrase.lower() in text for phrase in sm.get("any", [])):
        return True
    groups = sm.get("groups") or []
    return bool(groups) and all(any(term.lower() in text for term in group) for group in groups)


def _is_defect_claim(finding: dict) -> bool:
    text = _norm(finding.get("message")).lower()
    compliant = ("符合", "合规", "齐全", "正常", "无误", "正确", "满足要求", "没有问题")
    return not any(w in text for w in compliant)


def _numeric_charge_current(ev: dict, criteria: dict) -> str:
    """返回 hit / wrong_value / pending_human。"""
    msg = ev["message"]
    low = msg.lower()
    formula = all(str(t).lower() in low for t in criteria.get("formulaTokens", []))
    params = all(any(str(pat).lower() in low for pat in grp.get("patterns", [])) for grp in criteria.get("requiredParams", []))
    results = [float(x) for x in re.findall(r"(\d+(?:\.\d+)?)\s*ma\b", low)]
    res = criteria.get("result") or {}
    exp, tol = float(res.get("expected", 600)), float(res.get("tolerancePct", 10))
    in_range = [r for r in results if abs(r - exp) <= exp * tol / 100.0]
    if formula and params and in_range:
        return "hit"
    if results:
        return "wrong_value"
    return "pending_human"


def score_case(case_name: str, output: dict, ctx: dict, info: dict,
               engine_kind: str = "llm") -> dict:
    findings = output.get("findings") or []
    known_nets = [n.get("net") for n in (ctx or {}).get("nets") or []]

    if case_name == "case1_clean_mcu":
        fp, pending = [], []
        for f in findings:
            cls = classify_nc(f, ctx)
            entry = {"category": f.get("category"), "designator": f.get("designator"), "pin": f.get("pin"), "net": f.get("net"), "ncClass": cls}
            if cls in ("allowed_nc", "contradicted"):
                fp.append(entry)
            else:
                pending.append(entry)
        return {"scorerVersion": SCORER_VERSION,
                "zeroFalsePositive": len(fp) == 0,
                "findingCount": len(findings),
                "falsePositives": [e["category"] for e in fp],
                "falsePositiveCount": len(fp),
                "pendingVerification": pending, "pendingVerificationCount": len(pending)}

    gt_path = info.get("groundTruth")
    if not gt_path or not (WS / gt_path).exists():
        return {"skipped": True, "reason": "无真值文件"}
    gt = json.loads((WS / gt_path).read_text(encoding="utf-8"))

    if case_name == "case2_injected":
        defects = gt["defects"]
        located: list[str] = []
        detected_only: list[str] = []
        duplicates: dict[str, int] = {}
        wrong_location: list[dict] = []
        pending: list[dict] = []
        fp_nc: list[dict] = []
        fp_contradicted: list[dict] = []
        used_defects: set[str] = set()
        for f in findings:
            ev = _evidence(f, known_nets)
            matched_full = None
            matched_cat_net = None
            for d in defects:
                spec = _match_spec_for_defect(d)
                if _cat_ok(ev, spec) and _net_ok(ev, spec.get("nets", [])):
                    matched_cat_net = d
                    if _loc_ok(ev, spec.get("location") or {}):
                        matched_full = d
                        break
            if matched_full is not None:
                did = matched_full["id"]
                if did in used_defects:
                    duplicates[did] = duplicates.get(did, 0) + 1
                else:
                    used_defects.add(did)
                    located.append(did)
                continue
            if matched_cat_net is not None:
                wrong_location.append({"defectId": matched_cat_net["id"], "category": f.get("category"),
                                       "designator": f.get("designator"), "pin": f.get("pin"), "net": f.get("net"),
                                       "reason": "类别+网络正确但定位关系不符（位号/引脚错误）"})
                continue
            cls = classify_nc(f, ctx)
            entry = {"category": f.get("category"), "designator": f.get("designator"), "pin": f.get("pin"), "net": f.get("net"), "ncClass": cls, "message": f.get("message")}
            if cls == "allowed_nc":
                fp_nc.append(entry)
            elif cls == "contradicted":
                fp_contradicted.append(entry)
            else:
                pending.append(entry)
        for d in defects:
            if d["id"] not in used_defects and any(w["defectId"] == d["id"] for w in wrong_location):
                detected_only.append(d["id"])
        missed = [d["id"] for d in defects if d["id"] not in used_defects]
        fp = fp_nc + fp_contradicted
        return {"scorerVersion": SCORER_VERSION,
                "detectionRate": f"{len(located)}/{len(defects)}",
                "locatedCount": len(located), "located": located,
                "hit": located, "missed": missed,
                "detectedCategoryAndNetOnly": detected_only,
                "wrongLocation": wrong_location,
                "duplicates": duplicates, "duplicateCount": sum(duplicates.values()),
                "falsePositives": [e["category"] for e in fp],
                "falsePositiveCount": len(fp),
                "falsePositivesNC": fp_nc, "falsePositivesContradicted": fp_contradicted,
                "pendingVerification": pending, "pendingVerificationCount": len(pending),
                "sideEffectFindings": [],
                "patchFindingCount": len(output.get("patches") or [])}

    if case_name == "case3_555_breathing":
        points = gt["reviewPoints"]
        positive = [p for p in points if not p.get("isNegativeControl")]
        negative = [p for p in points if p.get("isNegativeControl")]
        detail: list[dict] = []
        for p in positive:
            pid, kind = p["id"], p.get("kind", "qualitative")
            status, reason = "miss", ""
            for f in findings:
                ev = _evidence(f, known_nets)
                if kind == "defect_auto":
                    spec = _match_spec_for_defect({"category": p["category"], "expectedNet": (p.get("evidence") or {}).get("net"), **({"match": p["match"]} if p.get("match") else {})})
                    if _cat_ok(ev, spec) and _net_ok(ev, spec.get("nets", [])) and _loc_ok(ev, spec.get("location") or {}):
                        status, reason = "hit", "结构化匹配（类别+网络+定位）"
                        break
                elif kind == "numeric_auto":
                    crit = p.get("numericCriteria") or {}
                    if _semantic_match(p, f) or "1200" in ev["message"] or "PROG" in ev["message"].upper():
                        r = _numeric_charge_current(ev, crit)
                        if r == "hit":
                            status, reason = "hit", "公式+参数+结果齐备"
                            break
                        if r == "wrong_value" and status == "miss":
                            status, reason = "wrong_value", "有电流结果但不在600mA±10%区间内，关键词齐全不计命中"
                        elif r == "pending_human" and status == "miss":
                            status, reason = "pending_human", "提及充电电流但缺公式/参数/结果中的必要证据"
                elif kind == "numeric_pending_human":
                    status, reason = "pending_human", "自动评分不可靠（双路参数角色需逐脚确认），待人工核验"
                else:  # qualitative
                    if _semantic_match(p, f):
                        status, reason = "qualitative_hit", "定性要点锚点齐备（单独统计，不计缺陷检出）"
                        break
                    if status == "miss" and p["category"] in ev["category"]:
                        status = "miss"
            detail.append({"id": pid, "kind": kind, "status": status, "reason": reason})
        by_id = {d["id"]: d for d in detail}
        def _hit(pid):
            return by_id.get(pid, {}).get("status") in ("hit", "qualitative_hit")
        auto_ids = [p["id"] for p in positive if p.get("autoDetectable")]
        manual_ids = [p["id"] for p in positive if not p.get("autoDetectable")]
        qualitative_ids = [p["id"] for p in positive if p.get("kind") == "qualitative"]
        numeric_ids = [p["id"] for p in positive if p.get("kind") == "numeric_auto"]
        pending_ids = [p["id"] for p in positive if p.get("kind") == "numeric_pending_human"]
        core = [p["id"] for p in positive if p.get("isCoreDefect")]
        fp = []
        for p in negative:
            for f in findings:
                if _semantic_match(p, f) and _is_defect_claim(f):
                    fp.append(p["id"])
                    break
        if engine_kind == "oracle":
            assessed = auto_ids; track = "oracle_deterministic"
            pending_list = manual_ids
            pending_human = [i for i in pending_ids]
        else:
            assessed = [p["id"] for p in positive if p["id"] not in pending_ids]
            track = "llm_full_semantic"
            pending_list = []
            pending_human = pending_ids
        hit = [i for i in assessed if _hit(i)]
        missed = [i for i in assessed if not _hit(i) and by_id[i]["status"] != "pending_human"]
        return {"scorerVersion": SCORER_VERSION, "scoringTrack": track,
                "pointHitRate": (f"{len(hit)}/{len(assessed)}" if assessed else "—"),
                "assessedPointCount": len(assessed),
                "autoDetectable": (f"{len([i for i in auto_ids if _hit(i)])}/{len(auto_ids)}" if auto_ids else "—"),
                "qualitativeHitRate": (f"{len([i for i in qualitative_ids if _hit(i)])}/{len(qualitative_ids)}" if qualitative_ids else "—"),
                "numericHitRate": (f"{len([i for i in numeric_ids if _hit(i)])}/{len(numeric_ids)}" if numeric_ids else "—"),
                "defectHitRate": (f"{len([i for i in auto_ids if _hit(i)])}/{len(auto_ids)}" if auto_ids else "—"),
                "hit": hit, "missed": missed,
                "manualReviewPending": pending_list,
                "pendingHuman": pending_human, "pendingHumanCount": len(pending_human),
                "semanticMissed": ([] if engine_kind == "oracle" else [i for i in manual_ids if i not in pending_ids and not _hit(i)]),
                "coreHitRate": f"{len([c for c in core if _hit(c)])}/{len(core)}" if core else "—",
                "coreMissed": [c for c in core if not _hit(c)],
                "falsePositives": fp, "pointDetail": detail}

    return {"skipped": True}


def rescore_report(report: dict, scorer_version: str = SCORER_VERSION) -> dict:
    """对历史报告的已归档 findings 用当前评分器重新评分；不改原报告。

    注意：历史 findings 产生于旧基准输入，用当前真值重评分仅用于展示评分规则
    变化的影响，不构成新基准上的可比成绩。无 findings 归档的用例标 skipped。
    """
    out_results = []
    for result in report.get("results") or []:
        cases_out = {}
        for cname, case in (result.get("cases") or {}).items():
            findings = case.get("findings")
            if findings is None:
                cases_out[cname] = {"skipped": True, "reason": "历史记录无 findings 归档"}
                continue
            ctx = {}
            snap = WS / "tests" / "cases" / cname / "context_snapshot.json"
            if snap.exists():
                ctx = json.loads(snap.read_text(encoding="utf-8"))
            try:
                info = registry.case(cname)
            except Exception:
                info = {}
            new_score = score_case(cname, {"findings": findings, "patches": case.get("patches") or []},
                                   ctx, info, engine_kind="oracle" if is_oracle(result) else "llm")
            cases_out[cname] = {"oldScore": case.get("score"), "newScore": new_score}
        out_results.append({"provider": result.get("provider"), "displayName": result.get("displayName"),
                            "status": result.get("status"), "cases": cases_out})
    return {"scorerVersion": scorer_version, "sourceGeneratedAt": report.get("generatedAt"),
            "note": "历史 findings 源自旧基准输入；本次重评分换用当前真值与评分器，仅作规则影响对照，不作可比成绩。",
            "results": out_results}


def _probe_endpoint(api_base: str, timeout: int = 3) -> bool:
    """探测本地服务是否在线（不消耗 token）。"""
    try:
        base = api_base.rstrip("/")
        url = base + "/models" if base.endswith("/v1") else base + "/v1/models"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status < 500
    except Exception:  # noqa: BLE001
        return False


class UnsafeBenchmarkPath(RuntimeError):
    """旧 benchmark 写入路径不安全，已在任何 EDA 调用之前明确拒绝。"""


def _load_frozen_input(case_name: str) -> dict:
    """只读评测统一从冻结快照读取（任务书 06 R3 整改 1）。

    不打开任何工程、不建会话；缺文件则明确报错而不是回退去打开 EDA。
    """
    path = FROZEN_ROOT / case_name / "input.json"
    if not path.is_file():
        raise RuntimeError(f"缺冻结快照: {path}（只读评测必须从冻结输入读取）")
    return json.loads(path.read_text(encoding="utf-8"))


def _create_controlled_copy(cli, case_name: str) -> tuple:
    """在**新建空白无头会话**里建一个专用副本，并核验身份（R2 整改 2）。

    与 `agent_review.cmd_copy` 共用同一套受控逻辑：
      1. 开空白无头会话（不加载任何既有工程）；
      2. 在其中 createProject + createBoard，要求目标板为空；
      3. 绑定并复核工程 UUID / 原理图 / 图页；
      4. 要求 UUID 与注册表注入态不同（所有权核验，而非"目录名"）。

    返回 ``(toolkit, session, meta)``。任何一步不满足都抛错，**不打开任何既有工程**。
    """
    from builder import CaseBuilder
    from build_case1 import CASE1_BOM, build_netlist

    sess = cli.open_blank()
    try:
        project_name = f"tx06_bench_{case_name}_{int(time.time())}"
        b = CaseBuilder(cli, sess.session_id, logger=lambda m: None)
        created_uuid = b.create_project(project_name, project_name)
        board = b.create_board()
        if board.get("partCount", 0) != 0:
            raise RuntimeError(f"受控副本目标板非空（{board['partCount']} 器件），拒绝继续")
        tk = b.attach()
        # 任务书 06 R3 整改 1：由**创建结果**记录预期 UUID 和会话
        pages = ((board.get("schematic") or {}).get("pages") or [{}])
        identity = {
            "sessionId": str(sess.session_id),
            "projectId": str(created_uuid or getattr(b, "project_uuid", "")),
            "pageUuid": str(pages[0].get("uuid") or ""),
            "schematicName": str((board.get("schematic") or {}).get("name") or ""),
            "pageName": str(pages[0].get("name") or ""),
            "projectName": project_name,
        }
        if not identity["projectId"] or not identity["pageUuid"] or not identity["schematicName"]:
            raise RuntimeError(f"受控副本身份不完整（创建结果缺 UUID/页）: {identity}")
        registry_uuid = str((registry.case(case_name) or {}).get("projectUuid") or "")
        if registry_uuid and identity["projectId"] == registry_uuid:
            raise RuntimeError("受控副本 UUID 与注册表注入态相同，拒绝写入")
        # 用编辑器权威信息（实时回读）独立核对身份
        live = tk.extract_electrical_context(include_coords=False)
        live_meta = (live or {}).get("meta") or {}
        for key in ("projectId", "pageUuid", "schematicName", "pageName"):
            got = str(live_meta.get(key) or "")
            if got and got != identity.get(key):
                raise RuntimeError(f"受控副本身份冲突：{key} 期望 {identity.get(key)!r} 实际 {got!r}")
        # 建图：case1 用完整合规 BOM；case2 用注入 BOM（剔除 R4/C3/C6、C1 换 6.3V、加 U4）
        if case_name == "case1_clean_mcu":
            b.place_all(CASE1_BOM)
            build_netlist(b, tk)
        else:
            from build_case2 import (CAP_6V3_BOM_ITEM, SENSOR_5V,
                                     build_u4_connections)
            bom = []
            for item in CASE1_BOM:
                if item["designator"] in ("R4", "C3", "C6"):
                    continue
                bom.append(CAP_6V3_BOM_ITEM if item["designator"] == "C1" else item)
            bom.append(SENSOR_5V)
            b.place_all(bom)
            build_netlist(b, tk, scl_pullup=False, decoupling_100nf=False)
            build_u4_connections(b)
        # 建图后再次用权威信息复核身份未变
        live2 = tk.extract_electrical_context(include_coords=False)
        live_meta2 = (live2 or {}).get("meta") or {}
        for key in ("projectId", "pageUuid", "schematicName", "pageName"):
            got = str(live_meta2.get(key) or "")
            if got and got != identity.get(key):
                raise RuntimeError(f"建图后身份变化：{key} 期望 {identity.get(key)!r} 实际 {got!r}")
        identity["built"] = True
        return tk, sess, identity
    except Exception:
        # 任务书 06 R3 整改 1：构建异常必须释放自己开的会话（open 1 → close 1）
        try:
            cli.close(sess)
        except Exception:  # noqa: BLE001
            pass
        raise


def _newest_case_dir(case_name: str) -> str:
    """【已停用 —— 任务书 06 R2 整改 2】

    旧实现按目录名前缀排序取末项来"猜"刚建好的副本。审计指出：
    排序靠后的同名陌生目录无法证明归属，只排除一个注册 UUID 也不够。
    **按目录名搜索不能代替所有权核验**，因此该函数不再做任何搜索，
    直接抛错；所有写入必须走 `run_provider` 中的受控副本路径
    （新建空白会话 → createProject → 核验 UUID/页 → 写入）。
    """
    raise UnsafeBenchmarkPath(
        f"{case_name}: 禁止按目录名猜测副本归属（06 R2 整改 2）。"
        f"写入必须使用本进程新建并核验过 UUID/图页的空白副本。")


def _semantic_targets_for(patches: list[dict], ctx: dict) -> list[dict]:
    """由**内核**按现场拓扑把补丁翻译成语义目标契约（任务书 06 §3.2.3）。

    模型只提出「修哪个缺陷」，目标契约的字段（网络、对端网、阻值/容值区间）
    由这里依据现场上下文确定，模型不能自定通过条件。
    不支持的补丁类型不产生目标（=> 该次写入不授予语义通过，而不是默认放行）。
    """
    try:
        from lce_specguard.evidence_gate import (ContextView, PULLUP_MAX_OHMS,
                                                 PULLUP_MIN_OHMS,
                                                 DECOUPLING_MIN_UF,
                                                 DECOUPLING_MAX_UF)
    except Exception:  # noqa: BLE001
        return []
    view = ContextView(ctx or {})
    out: list[dict] = []
    for p in patches or []:
        op = (p or {}).get("op")
        if op == "add_pullup":
            net = (p.get("net") or "").strip()
            if not net:
                at = str(p.get("at") or "")
                if "." in at:
                    des, pin = at.split(".", 1)
                    net = view.pin_net(des, pin) or ""
            supply = (p.get("to") or "").strip()
            if net and supply:
                out.append({"targetId": f"missing_pullup:{net}",
                            "category": "missing_pullup", "net": net,
                            "supplyNet": supply,
                            "resistanceOhms": {"min": PULLUP_MIN_OHMS,
                                               "max": PULLUP_MAX_OHMS},
                            "expectedValue": p.get("value")})
        elif op == "add_decoupling":
            net = (p.get("net") or "").strip()
            if not net:
                at = str(p.get("at") or "")
                if "." in at:
                    des, pin = at.split(".", 1)
                    net = view.pin_net(des, pin) or ""
            ground = (p.get("to") or "GND").strip()
            if net:
                out.append({"targetId": f"missing_decoupling:{net}",
                            "category": "missing_decoupling", "net": net,
                            "groundNet": ground,
                            "capacitanceRangeUF": [DECOUPLING_MIN_UF,
                                                   DECOUPLING_MAX_UF],
                            "expectedValue": p.get("value")})
        # set_param / add_wire 等：本轮不授予语义通过，故不生成目标
    return out


def _rebuild_case(case_name: str) -> str:
    """【已停用 —— 任务书 06 R2 整改 2】

    旧实现调构建脚本建工程，再用 `_newest_case_dir` 按名字猜目录，
    随后 `cli.open_project(target_proj)` 打开该目录 —— 既靠猜归属，
    又可能打开陌生/既有工程。整条路径在 EDA 调用前即拒绝。
    """
    raise UnsafeBenchmarkPath(
        f"{case_name}: 旧副本重建路径已停用（06 R2 整改 2）。"
        f"请使用受控入口：新建空白无头会话并在其中 createProject，"
        f"核验 UUID/图页/会话后再写入。")


def _warm_editor() -> None:
    """【已停用 —— 任务书 06 R3 整改 1】

    评测只读从冻结快照读取，不预热、不打开任何工程/会话。
    """
    log("  [预热已停用] 只读评测从冻结快照读取，不打开 EDA 会话")


def _close_all_sessions() -> None:
    """【已停用 —— 任务书 06 §2 明确禁止全局清会话】

    旧实现会遍历 `session list` 把**所有**未关闭会话一律关闭，包括用户手工打开的
    窗口、其它任务正在使用的会话、以及正式设计所在的编辑器。这属于跨任务破坏性
    操作，已在本轮删除其行为。

    现在的做法：每个 Case 只关闭**本进程自己打开**的那个会话（见 run_provider 的
    finally 分支），并用 `lce_specguard.session_scope.SessionScope` 记录所有权台账。
    本函数保留为空壳只为兼容既有调用点，**不再关闭任何会话**。
    """
    return None


# ================================================================== 单模型运行

def run_provider(name: str, prov: dict, cases: list[str], skill: str,
                 cfg: dict, allow_write: bool) -> dict:
    display = prov.get("displayName", name)
    banner(f"{display}  ({prov.get('model', 'oracle')})")

    is_oracle = name == "oracle"
    if not is_oracle and not has_key(prov):
        log(f"  跳过：未配置 {prov.get('envKey')}")
        return {"provider": name, "displayName": display,
                "version": prov.get("version"), "status": "untested",
                "cases": {}, "totalMs": 0,
                "reason": f"未配置密钥 {prov.get('envKey')}"}

    # 本地服务（Ollama 等）先探活，连不上就别浪费一次工程打开
    if prov.get("envKeyOptional") and prov.get("protocol") == "openai":
        if not _probe_endpoint(prov["apiBase"]):
            log(f"  跳过：{prov['apiBase']} 未响应（服务未启动）")
            return {"provider": name, "displayName": display,
                    "version": prov.get("version"), "status": "unreachable",
                    "cases": {}, "totalMs": 0,
                    "reason": f"{prov['apiBase']} 未响应"}

    result: dict = {
        "provider": name, "displayName": display,
        "version": prov.get("version") or prov.get("model"),
        "protocol": prov.get("protocol", "oracle"),
        "status": "ok", "cases": {}, "totalMs": 0,
        "datasetValidation": dict(cfg.get("datasetValidation") or {"validated": False}),
    }
    started = time.time()

    for case_name in cases:
        info = registry.case(case_name)
        proj = registry.project_name(case_name)
        read_only = bool(info.get("readOnly"))
        # 任务书 06 R3 整改 1：**只读评测一律从冻结快照读取**，不打开任何工程、
        # 不预热、不建会话。写回在 benchmark 旧入口中禁用（见下），写路径统一
        # 走 scripts/agent_review.py copy 的受控副本 + LiveSource 安全执行器。
        case_rec: dict = {"project": proj, "readOnly": read_only,
                          "source": "frozen_snapshot"}
        try:
            ctx = _load_frozen_input(case_name)
            t0 = time.time()

            if is_oracle:
                out = run_oracle(ctx, case_name)
            else:
                prompt = build_prompt(ctx, skill, case_name)
                adapter = ADAPTERS[prov["protocol"]]
                raw = adapter(prov, prompt,
                              cfg["defaults"]["timeoutSec"],
                              cfg["defaults"]["maxTokens"])
                out = extract_json(raw)
            case_rec["inferenceMs"] = int((time.time() - t0) * 1000)

            case_rec["findings"] = out.get("findings") or []
            case_rec["patches"] = out.get("patches") or []
            case_rec["score"] = score_case(
                case_name, out, ctx, info,
                engine_kind="oracle" if is_oracle else "llm")
            case_rec["findingCount"] = len(out.get("findings") or [])
            log(f"  {case_name:<20} 推理 {case_rec['inferenceMs']:>6}ms  "
                f"检出 {case_rec['findingCount']} 条")

            patches = out.get("patches") or []
            if read_only and patches:
                case_rec["patch"] = {"skipped": True,
                                     "reason": "工程标记 readOnly，跳过补丁执行（未调用 dry_run）"}
                log(f"    [只读] 拒绝写回（{len(patches)} 条补丁）")
            elif patches and allow_write:
                # 任务书 06 R3 整改 1：旧 benchmark 写入口（直接调补丁接口）已停用。
                # 在任何 EDA 调用前明确拒绝并返回原因；写回只走 agent_review copy。
                case_rec["patch"] = {
                    "skipped": True,
                    "reason": "旧 benchmark 写入口已停用（任务书 06 R3 整改 1）："
                              "benchmark 只做冻结快照上的只读评测；"
                              "写回请使用 scripts/agent_review.py copy"
                              "（共用受控副本与 LiveSource 安全执行器）",
                }
                log("    [写入口已停用] 旧 benchmark 不再直接调补丁接口，零写入")
            else:
                case_rec["patch"] = {"skipped": True, "reason": "无补丁或未允许写入"}

            result["cases"][case_name] = case_rec
        except urllib.error.URLError as exc:
            case_rec["error"] = str(exc)
            result["cases"][case_name] = case_rec
            log(f"  [ERR] {case_name}: {exc}")
            # 连接被拒 = 服务没起（如 Ollama 未启动），不是模型能力失败。
            # 必须如实标注，不能算作 FAIL。
            result["status"] = "unreachable"
            result["reason"] = f"无法连接 {prov.get('apiBase')}：{exc}"
        except (CliError, ProviderError, OSError) as exc:
            case_rec["error"] = str(exc)
            result["cases"][case_name] = case_rec
            log(f"  [ERR] {case_name}: {exc}")
            result["status"] = "partial"

    result["totalMs"] = int((time.time() - started) * 1000)
    return result


# ================================================================== 文档生成

REQUIRED_CASES = ("case1_clean_mcu", "case2_injected", "case3_555_breathing")
ACCEPTANCE_LABELS = {
    "passed": "通过", "failed": "未通过", "incomplete": "不完整", "untested": "未测",
}


def is_oracle(result: dict) -> bool:
    return result.get("provider") == "oracle" or result.get("protocol") == "oracle"


def acceptance_requirements() -> dict:
    """从本地真值取样例规模；不连接编辑器或模型。"""
    c2 = registry.case(REQUIRED_CASES[1])
    c3 = registry.case(REQUIRED_CASES[2])
    gt2 = json.loads((WS / c2["groundTruth"]).read_text(encoding="utf-8"))
    gt3 = json.loads((WS / c3["groundTruth"]).read_text(encoding="utf-8"))
    points = gt3["reviewPoints"]
    positive = [p for p in points if not p.get("isNegativeControl")]
    pending_human = sum(1 for p in positive if p.get("kind") == "numeric_pending_human")
    return {
        "case2Defects": len(gt2["defects"]),
        "case3Points": len(positive) - pending_human,
        "case3PendingHuman": pending_human,
        "case3AutoPoints": sum(bool(p.get("autoDetectable")) for p in positive),
        "case3Core": sum(bool(p.get("isCoreDefect")) for p in positive),
        "case3NegativeControls": len(points) - len(positive),
    }


def _ratio(value: object, expected_total: int) -> tuple[int, int] | None:
    match = re.fullmatch(r"(\d+)/(\d+)", str(value))
    if not match:
        return None
    hit, total = map(int, match.groups())
    if total != expected_total or total <= 0 or hit > total:
        return None
    return hit, total



def compute_closed_loop(*, execution_success, erc_passed, netlist_passed, expected_passed,
                        status, rollback_verified, rollback_after_verify, manual_review_required) -> bool:
    """补丁闭环的唯一判定（生成侧与验收侧共用，任务书03A §4）。"""
    if manual_review_required or status not in ("COMMITTED", "ROLLED_BACK"):
        return False
    if not (execution_success and erc_passed is True and netlist_passed is True and expected_passed is True):
        return False
    if rollback_after_verify and not rollback_verified:
        return False
    return True


def patch_block_verdict(patch: dict) -> tuple[str, list[str]]:
    """评测补丁块判定（任务书03B §三）：独立字段计算，closedLoop 仅作汇总交叉核对。

    - 关键布尔须为严格 bool；null/字符串/数字 → incomplete（类型无法解释）。
    - manualReviewRequired 须严格 False；rollbackAfterVerify 须严格 bool。
    - applied 须正整数（排 bool）：值 ≤0 → failed；类型错 → incomplete。
    - ercErrorCount 须非负整数（排 bool）且为 0：>0/负数 → failed；类型错 → incomplete。
    - 演示模式（rollbackAfterVerify=True）要求终态 ROLLED_BACK 且 rollbackVerified/
      rollbackConsistent 严格 True；普通模式要求 COMMITTED（回滚字段不适用，不校验取值，
      但若存在仍须为 bool 或缺失——类型错按 incomplete）。
    - 独立条件全过但 closedLoop 非 True，或 closedLoop=True 但独立条件不全 → 矛盾 failed。
    - 字段缺失 → incomplete；明确冲突/坏数值 → failed（完整错误证据优先）。
    """
    if not isinstance(patch, dict) or not patch:
        return "incomplete", ["补丁块缺失"]
    conflicts: list[str] = []
    incomplete: list[str] = []

    def bool_field(key, expect=None):
        if key not in patch:
            incomplete.append(f"缺字段 {key}")
            return None
        v = patch.get(key)
        if type(v) is not bool:
            incomplete.append(f"{key} 类型非法（应为 bool，实际 {type(v).__name__}={v!r}）")
            return None
        if expect is not None and v is not expect:
            conflicts.append(f"{key}={v}（期望 {expect}）")
        return v

    def int_field(key):
        if key not in patch:
            incomplete.append(f"缺字段 {key}")
            return None
        v = patch.get(key)
        if type(v) is not int:  # bool 是 int 子类，type() 精确排除
            incomplete.append(f"{key} 类型非法（应为 int，实际 {type(v).__name__}={v!r}）")
            return None
        return v

    status = patch.get("transactionStatus")
    if status is None:
        incomplete.append("缺字段 transactionStatus")
    elif status in ("MANUAL_REVIEW", "REJECTED"):
        conflicts.append(f"transactionStatus={status}")

    demo = bool_field("rollbackAfterVerify")
    if demo is not False:
        # 显式 False 的回滚证据是明确坏证据（模式缺失时也不能被 incomplete 掩盖）
        if patch.get("rollbackVerified") is False:
            conflicts.append("rollbackVerified=false")
        if patch.get("rollbackConsistent") is False:
            conflicts.append("rollbackConsistent=false")
    exec_ok = bool_field("executionSuccess", expect=True)
    bool_field("ercPassed", expect=True)
    bool_field("netlistReadPassed", expect=True)
    bool_field("expectedChangesPassed", expect=True)
    bool_field("manualReviewRequired", expect=False)
    if demo is True:
        bool_field("rollbackVerified", expect=True)
        bool_field("rollbackConsistent", expect=True)
        if status is not None and status != "ROLLED_BACK":
            conflicts.append(f"演示模式要求终态 ROLLED_BACK，实际 {status!r}")
    elif demo is False:
        if status is not None and status != "COMMITTED":
            conflicts.append(f"普通提交模式要求终态 COMMITTED，实际 {status!r}")
        for key in ("rollbackVerified", "rollbackConsistent"):
            if key in patch and type(patch.get(key)) is not bool:
                incomplete.append(f"{key} 类型非法（普通模式虽不要求取值，类型仍须为 bool）")
    applied = int_field("applied")
    if applied is not None and applied <= 0:
        conflicts.append(f"applied={applied}（未执行有效补丁）")
    erc_n = int_field("ercErrorCount")
    if erc_n is not None and erc_n != 0:
        conflicts.append(f"ercErrorCount={erc_n}（须为 0）")
    closed = bool_field("closedLoop")
    # 独立条件汇总（忽略汇总布尔本身）
    independent_ok = not conflicts and not incomplete and exec_ok is True
    # 汇总矛盾仅在无 incomplete（类型/缺失）时升级为 failed；类型问题本身归证据不足
    if closed is True and not independent_ok and not incomplete:
        conflicts.append("closedLoop=true 与独立字段证据矛盾")
    if closed is False and independent_ok:
        conflicts.append("独立字段全过但 closedLoop=false，汇总与证据矛盾")
    if conflicts:
        return "failed", conflicts
    if incomplete:
        return "incomplete", incomplete
    if closed is not True:
        return "failed", ["closedLoop!=true（独立字段已全过却未闭环，矛盾）"]
    return "passed", []


def evaluate_acceptance(result: dict, requirements: dict | None = None) -> dict:
    """判定三例的诊断与补丁执行检查，不代表全部缺陷已修复或全板安全。

    已知失败优先于证据缺失；保留缺失项，避免局部失败被“不完整”掩盖。
    status 只表示运行状态，不能作为质量通过依据。
    """
    req = requirements if requirements is not None else acceptance_requirements()
    cases = result.get("cases") or {}
    if result.get("status") in ("untested", "unreachable") and not cases:
        return {"state": "untested", "failedChecks": [], "missingChecks": [],
                "reason": result.get("reason", "尚无样例记录")}
    failed, missing = [], []
    if result.get("status") != "ok":
        missing.append(f"运行未完整结束（{result.get('status', 'unknown')}）")

    for name in REQUIRED_CASES:
        case = cases.get(name) or {}
        if not case or case.get("error"):
            missing.append(f"{name}：缺少有效记录" + (f"（{case['error']}）" if case.get("error") else ""))
            continue
        patch = case.get("patch") or {}
        if patch.get("error"):
            failed.append(f"{name}：补丁执行失败")
        score = case.get("score") or {}
        if not score or score.get("skipped"):
            missing.append(f"{name}：缺少有效评分")
            continue
        if name == REQUIRED_CASES[0]:
            if "zeroFalsePositive" not in score or "findingCount" not in score:
                missing.append("Case 1：缺少误报证据")
            elif score["zeroFalsePositive"] is not True:
                failed.append("Case 1：存在已确认误报（含合法 NC 被误报）")
            elif not isinstance(score.get("pendingVerificationCount"), int):
                missing.append("Case 1：缺少待核实项证据（评分器版本过旧或字段缺失）")
            elif score["pendingVerificationCount"] != 0:
                missing.append("Case 1：存在待核实项未处理，不能发布质量通过")
        elif name == REQUIRED_CASES[1]:
            rate = _ratio(score.get("detectionRate"), req["case2Defects"])
            if rate is None:
                missing.append("Case 2：检出率缺失或与当前真值不符")
            elif rate[0] != rate[1]:
                failed.append("Case 2：存在漏报")
            if not isinstance(score.get("falsePositiveCount"), int):
                missing.append("Case 2：缺少误报计数")
            elif score["falsePositiveCount"] != 0:
                failed.append("Case 2：存在已确认误报")
            if not isinstance(score.get("pendingVerificationCount"), int):
                missing.append("Case 2：缺少待核实项证据（评分器版本过旧或字段缺失）")
            elif score["pendingVerificationCount"] != 0:
                missing.append("Case 2：存在待核实项未处理，不能发布质量通过")
            if patch.get("error"):
                pass  # 上面已记录执行失败。
            elif patch.get("skipped") or not patch:
                missing.append("Case 2：未验证补丁执行与回滚")
            else:
                # 共用判定逻辑（生成侧 compute_closed_loop + 此 verdict）：矛盾→failed，缺证据→incomplete
                verdict, reasons = patch_block_verdict(patch)
                if verdict == "failed":
                    failed.append("Case 2：补丁执行/复验/回滚证据冲突或未通过（" + "；".join(reasons) + "）")
                elif verdict == "incomplete":
                    missing.append("Case 2：补丁证据不完整（" + "；".join(reasons) + "，旧记录不追认）")
        else:
            total = req["case3AutoPoints"] if is_oracle(result) else req["case3Points"]
            rate = _ratio(score.get("pointHitRate"), total)
            core = _ratio(score.get("coreHitRate"), req["case3Core"])
            expected_track = "oracle_deterministic" if is_oracle(result) else "llm_full_semantic"
            if score.get("scoringTrack") != expected_track or rate is None:
                missing.append("Case 3：评分轨道或要点数与当前真值不符")
            elif rate[0] * 10 < rate[1] * 9:
                failed.append("Case 3：要点识别率低于 90%")
            if core is None:
                missing.append("Case 3：缺少有效核心要点评分")
            elif core[0] != core[1]:
                failed.append("Case 3：核心要点未全部命中")
            if not is_oracle(result) and isinstance(score.get("pendingHumanCount"), int) and score["pendingHumanCount"] > 0:
                missing.append("Case 3：存在待人工核验项未确认，不能发布质量通过")
            elif not isinstance(score.get("pendingHumanCount"), int):
                missing.append("Case 3：缺少待人工核验项证据（评分器版本过旧或字段缺失）")
            if not isinstance(score.get("falsePositives"), list):
                missing.append("Case 3：缺少负向对照误报记录")
            elif score["falsePositives"]:
                failed.append("Case 3：负向对照报告与当前标注冲突")
    state = "failed" if failed else "incomplete" if missing else "passed"
    return {"state": state, "failedChecks": failed, "missingChecks": missing}


def dataset_is_validated(cfg: dict) -> bool:
    current = cfg.get("datasetValidation") or {}
    revision = current.get("revision")
    return (current.get("validated") is True and isinstance(revision, str)
            and bool(revision.strip()))


def has_valid_dataset_evidence(result: dict, cfg: dict) -> bool:
    """质量通过须绑定运行时已审计的基准版本，不能事后追认旧日志。"""
    current = cfg.get("datasetValidation") or {}
    captured = result.get("datasetValidation") or {}
    revision = current.get("revision")
    return (dataset_is_validated(cfg) and captured.get("validated") is True
            and captured.get("revision") == revision)


def summarize_acceptance(results: list[dict], cfg: dict,
                         requirements: dict | None = None) -> dict:
    """同一厂商仅计一次；多个版本有一份完整通过记录即可计通过。"""
    req = requirements if requirements is not None else acceptance_requirements()
    groups: dict[str, list[str]] = {}
    record_groups: dict[str, list[str]] = {}
    oracle = []
    for result in results:
        outcome = evaluate_acceptance(result, req)
        if is_oracle(result):
            oracle.append(outcome)
            continue
        provider = result.get("provider") or result.get("displayName", "unknown")
        spec = cfg.get("providers", {}).get(provider, {})
        vendor = result.get("vendor") or spec.get("vendor") or provider
        record_groups.setdefault(vendor, []).append(outcome["state"])
        quality_state = outcome["state"]
        if quality_state == "passed" and not has_valid_dataset_evidence(result, cfg):
            quality_state = "incomplete"
        groups.setdefault(vendor, []).append(quality_state)
    counts = {state: 0 for state in ACCEPTANCE_LABELS}
    for states in groups.values():
        state = next(s for s in ("passed", "failed", "incomplete", "untested") if s in states)
        counts[state] += 1
    return {**counts, "tested": len(groups) - counts["untested"],
            "total": len(groups), "oracle": oracle,
            "recordPassed": sum("passed" in states for states in record_groups.values()),
            "datasetValidated": dataset_is_validated(cfg)}


def render_matrix(results: list[dict], cfg: dict, *, generated_at: str | None = None) -> str:
    ts = generated_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    req = acceptance_requirements()
    L: list[str] = []
    L.append("# 多模型兼容性评测成绩单")
    L.append("")
    L.append(f"> 自动生成于 {ts}，请勿手工编辑。重新生成：@@@python scripts/benchmark_models.py@@@")
    L.append("")
    L.append("## 评测口径")
    L.append("")
    L.append("**同一份代码 + 同一套 SKILL.md + 同一组样例，只换推理引擎。**")
    L.append("")
    L.append("| 项 | 说明 |")
    L.append("| --- | --- |")
    L.append("| 输入 | 各 Case 的 @@@extract_electrical_context@@@ 压缩拓扑（模型看不到工程文件） |")
    L.append("| 指令 | @@@skills/lce-specguard/SKILL.md@@@ 标准审查 SOP |")
    L.append("| 输出协议 | 结构化 JSON：@@@findings@@@（缺陷诊断）+ @@@patches@@@（修复指令） |")
    L.append("| 判定权 | 由确定性内核按真值文件比对，**不由模型自评** |")
    L.append("| 补丁执行检查 | 真实嘉立创 CLI @@@apply_schematic_patch@@@ + @@@erc_check@@@ + 自动回滚；ERC 为 0 不代表全部缺陷已修复 |")
    L.append("| 只读保护 | @@@case3_555_breathing@@@ 标记 @@@readOnly@@@，跳过补丁执行（未调用 dry_run） |")
    L.append(f"| Case 3 双轨 | Oracle 考核 {req['case3AutoPoints']} 项确定性要点；真实 LLM 考核 {req['case3Points']} 项正向语义要点，核心 {req['case3Core']} 项 |")
    L.append("| 记录检查通过条件 | Case 1 无 findings；Case 2 标注类别检出完整、当前评分未计额外报告且补丁执行/ERC/回滚检查通过；Case 3 要点覆盖 ≥90%、核心完整、负向对照零误报 |")
    L.append("| 证据边界 | 按现有标注评分；Case 2 为类别级命中，未验收引脚定位，侧效应类别被豁免计数，额外报告尚未逐条核实为物理误报；Case 3 为短语/语义锚点覆盖，不等于论断正确率。基准物理真值待审计 |")
    dataset = cfg.get("datasetValidation") or {}
    dataset_validated = dataset_is_validated(cfg)
    dataset_reason = dataset.get("reason") or "基准物理真值尚未审计通过"
    L.append(f"| 基准有效性门禁 | {'已审计通过' if dataset_validated else '未通过'}：{dataset_reason}；未通过时不发布模型质量通过 |")
    L.append("| 运行证据绑定 | 模型质量通过还须记录运行时 validated=true 且非空 revision 与当前审计版本一致；历史记录缺少该证据不追认通过 |")
    L.append("")
    L.append("## 成绩矩阵")
    L.append("")
    L.append("| 厂商 / 基准 | 模型 / 版本 | Case 1 无 findings | Case 2 类别检出 | Case 2 额外报告（当前计数） | 补丁执行检查 | Case 3 要点覆盖 | Case 3 核心 | 耗时 | 运行状态 | 当前标注记录检查 | 模型质量验收 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")

    for r in results:
        outcome = evaluate_acceptance(r, req)
        acceptance_txt = ACCEPTANCE_LABELS[outcome["state"]]
        quality_txt = ("不适用（规则基准）" if is_oracle(r) else
                       ("待基准审计" if not dataset_validated else "缺少匹配的基准验证证据")
                       if outcome["state"] == "passed" and not has_valid_dataset_evidence(r, cfg) else
                       acceptance_txt)
        if r["status"] == "untested" and not r.get("cases"):
            L.append(f"| {r['displayName']} | — | 待测（未配置密钥） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 待测 | {acceptance_txt} | {quality_txt} |")
            continue
        if r["status"] == "unreachable" and not r.get("cases"):
            L.append(f"| {r['displayName']} | {r.get('version') or '—'} | "
                     f"待测（无法连接） | 待测 | 待测 | 待测 | 待测 | 待测 | — | 未连接 | {acceptance_txt} | {quality_txt} |")
            continue

        cases = r.get("cases") or {}
        c1 = cases.get("case1_clean_mcu") or {}
        c2 = cases.get("case2_injected") or {}
        c3 = cases.get("case3_555_breathing") or {}
        s1 = c1.get("score") or {}
        s2 = c2.get("score") or {}
        s3 = c3.get("score") or {}
        p2 = c2.get("patch") or {}

        c1_txt = "PASS" if s1.get("zeroFalsePositive") else (
            f"FAIL({s1.get('findingCount', '?')})" if s1 else "—")
        c2_txt = s2.get("detectionRate", "—")
        c2_fp = str(s2.get("falsePositiveCount", "—"))
        if p2.get("closedLoop"):
            patch_txt = "PASS" if p2.get("rollbackConsistent") else "部分"
        elif p2.get("error"):
            patch_txt = "FAIL"
        elif p2.get("skipped"):
            patch_txt = "跳过"
        else:
            patch_txt = "—"
        c3_txt = s3.get("pointHitRate", "—")
        c3_core = s3.get("coreHitRate", "—")
        L.append(f"| {r['displayName']} | {r.get('version') or '—'} | {c1_txt} | {c2_txt} | "
                 f"{c2_fp} | {patch_txt} | {c3_txt} | {c3_core} | "
                 f"{r.get('totalMs', 0)/1000:.1f}s | {r['status']} | {acceptance_txt} | {quality_txt} |")

    summary = summarize_acceptance(results, cfg, req)
    L.append("")
    L.append(f"**模型接入厂商已测 {summary['tested']} 家：模型质量验收通过 {summary['passed']} 家，"
             f"未通过 {summary['failed']} 家，不完整 {summary['incomplete']} 家；未测 {summary['untested']} 家。**")
    L.append(f"当前标注记录检查通过 {summary['recordPassed']} 家；基准有效性门禁{'已通过' if dataset_validated else '未通过'}。")
    if summary["oracle"]:
        states = "、".join(ACCEPTANCE_LABELS[o["state"]] for o in summary["oracle"])
        L.append(f"Oracle 确定性基准单列：{states}（不计入模型厂商数）。")
    L.append("")
    L.append("> 同一接入厂商只计一次；多版本任一完整记录通过才计该厂商通过。运行状态 ok 只表示流程结束。上述检查不构成全板安全或全部缺陷修复验收。")
    L.append("> 未配置密钥的厂商一律标注「待测（未配置密钥）」，**绝不伪造数据**。")
    problems = [(r, evaluate_acceptance(r, req)) for r in results]
    for result, outcome in problems:
        reasons = outcome["failedChecks"] + outcome["missingChecks"]
        if reasons:
            L.append(f"- {result['displayName']}：" + "；".join(reasons) + "。")
    L.append("")
    L.append("## 复现命令")
    L.append("")
    L.append("@@@powershell")
    L.append("# 1. 配置密钥（复制后填入任意一个或多个）")
    L.append("cp .env.example .env")
    L.append("")
    L.append("# 2. 跑全部已配置厂商")
    L.append("python scripts/benchmark_models.py")
    L.append("")
    L.append("# 3. 只跑确定性基准（无需任何密钥）")
    L.append("python scripts/benchmark_models.py --providers oracle")
    L.append("")
    L.append("# 4. 指定厂商与用例")
    L.append("python scripts/benchmark_models.py --providers oracle,deepseek --cases case1,case2")
    L.append("@@@")
    L.append("")
    L.append("## 测试样例与预期结果")
    L.append("")
    L.append("| Case | 工程 | 规模 | 预期结果 |")
    L.append("| --- | --- | --- | --- |")
    L.append("| Case 1 | case1_clean_mcu | 12 器件 / 7 网络 | 零误报：已确认误报 = 0 且待核实项 = 0 |")
    L.append("| Case 2 | case2_injected | 10 器件 / 8 网络 | 定位检出 4/4 项注入（类别+网络+定位三层），重复报告不重复计命中 |")
    L.append(f"| Case 3 | 555呼吸灯板（只读） | 31 器件 / 25 网络 | {req['case3Points']} 项正向语义要点、{req['case3NegativeControls']} 项负向对照、{req['case3Core']} 项核心；Oracle 仅考核 {req['case3AutoPoints']} 项确定性要点 |")
    L.append("")
    L.append("## 如何新增厂商")
    L.append("")
    L.append("1. 在 @@@configs/models_benchmark.json@@@ 的 @@@providers@@@ 下加一项：")
    L.append("")
    L.append("@@@json")
    L.append('"your_provider": {')
    L.append('  "displayName": "厂商显示名",')
    L.append('  "protocol": "openai",')
    L.append('  "apiBase": "https://api.example.com",')
    L.append('  "model": "model-name",')
    L.append('  "version": "model-name",')
    L.append('  "envKey": "YOUR_PROVIDER_API_KEY"')
    L.append("}")
    L.append("@@@")
    L.append("")
    L.append("2. 在 @@@.env@@@ 里加一行 @@@YOUR_PROVIDER_API_KEY=sk-xxx@@@")
    L.append("3. 重跑 @@@python scripts/benchmark_models.py@@@ —— 成绩单与 README 自动刷新")
    L.append("")
    L.append("支持三种 @@@protocol@@@：@@@openai@@@（绝大多数厂商兼容）、"
             "@@@anthropic@@@（Claude 原生）、@@@gemini@@@（Google 原生）。")
    L.append("")
    return "\n".join(L).replace("@@@", chr(96) * 3)


def update_readme(matrix_md: str) -> bool:
    """把矩阵表回填进 README 的标记块之间。"""
    start, end = "<!-- BENCHMARK_MATRIX_START -->", "<!-- BENCHMARK_MATRIX_END -->"
    if not README.exists():
        return False
    text = README.read_text(encoding="utf-8")
    if start not in text or end not in text:
        return False

    i = matrix_md.find("## 成绩矩阵")
    j = matrix_md.find("## 复现命令")
    snippet = matrix_md[i:j].rstrip() if i >= 0 and j > i else matrix_md

    new = re.sub(
        re.escape(start) + r".*?" + re.escape(end),
        lambda _m: start + "\n" + snippet + "\n" + end,
        text, flags=re.S)
    README.write_text(new, encoding="utf-8")
    return True


# ================================================================== 主流程

def main() -> int:
    ap = argparse.ArgumentParser(description="多模型兼容性评测 Harness")
    ap.add_argument("--providers", default="all", help="逗号分隔的厂商名，或 all")
    ap.add_argument("--cases", default="case1,case2,case3",
                    help="逗号分隔：case1,case2,case3")
    ap.add_argument("--no-write-docs", action="store_true")
    ap.add_argument("--allow-unvalidated-dataset", action="store_true",
                    help="显式允许在未审计通过的基准上做诊断运行；仍不授予模型质量通过")
    # 任务书 06 整改 P0：**默认只读**。首轮默认写回是错误设计——评测跑一次就会
    # 往工程里写图。现在必须显式 --allow-write 才写，且只允许写入自己新建并
    # 校验过 UUID/图页/会话的专用副本（见 _verified_disposable_copy）。
    ap.add_argument("--allow-write", dest="allow_write", action="store_true",
                    default=False,
                    help="显式授权真实写回（默认只读；写入仅限自建校验副本并自动回滚）")
    ap.add_argument("--no-allow-write", dest="allow_write", action="store_false",
                    help="强制关闭真实写回（默认即为关闭）")
    ap.add_argument("--rescore-report", help="对历史报告离线重新评分（不调用模型/编辑器，原报告不改）")
    ap.add_argument("--rescore-out", help="重新评分结果写入路径（默认 logs/rescore/<源文件名>_scorer<版本>.json）")
    args = ap.parse_args()

    if args.rescore_report:
        src = Path(args.rescore_report)
        report = json.loads(src.read_text(encoding="utf-8"))
        rescored = rescore_report(report)
        out = Path(args.rescore_out) if args.rescore_out else (LOG_ROOT.parent / "rescore" / f"{src.stem}_scorer{SCORER_VERSION}.json")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rescored, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"离线重新评分完成（scorer {SCORER_VERSION}），未改动原报告：{out}")
        return 0

    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    if not dataset_is_validated(cfg) and not args.allow_unvalidated_dataset:
        log("基准有效性门禁未通过：" + (cfg.get("datasetValidation", {}).get("reason") or "基准尚未审计通过"))
        log("本次未读取 .env、未启动编辑器或调用模型。先重建并审计基准；仅需诊断运行时显式加 --allow-unvalidated-dataset。")
        return 2
    load_env()

    case_map = {"case1": "case1_clean_mcu", "case2": "case2_injected",
                "case3": "case3_555_breathing"}
    cases = [case_map[c.strip()] for c in args.cases.split(",") if c.strip() in case_map]
    if not cases:
        log("没有有效用例")
        return 2

    all_providers = dict(cfg["providers"])
    if cfg.get("oracle", {}).get("enabled"):
        all_providers = {"oracle": {
            "displayName": cfg["oracle"]["displayName"],
            "version": cfg["oracle"]["version"],
            "protocol": "oracle",
        }, **all_providers}

    if args.providers == "all":
        chosen = list(all_providers)
    else:
        chosen = [p.strip() for p in args.providers.split(",") if p.strip()]
        for p in chosen:
            if p not in all_providers:
                log(f"未知厂商: {p}；可选: {sorted(all_providers)}")
                return 2

    skill = (WS / "skills" / "lce-specguard" / "SKILL.md").read_text(encoding="utf-8")

    banner("多模型兼容性评测")
    log(f"  用例: {', '.join(cases)}")
    model_providers = [p for p in chosen if p != "oracle"]
    configured = sum(has_key(all_providers[p]) for p in model_providers)
    log(f"  模型接入厂商: {len(model_providers)} 家（可尝试运行 {configured} 家）；Oracle {'单列' if 'oracle' in chosen else '未选择'}")

    # 预热已停用（只读评测从冻结快照读取，不打开任何 EDA 会话）；保留调用点以便
    # 未来若恢复预热仍受统一入口约束。
    _warm_editor()

    results = []
    for name in chosen:
        results.append(run_provider(name, all_providers[name], cases, skill,
                                    cfg, args.allow_write))
    requirements = acceptance_requirements()
    for result in results:
        result["acceptance"] = evaluate_acceptance(result, requirements)

    banner("汇总")
    for r in results:
        if r["status"] == "untested":
            log(f"  {r['displayName']:<24} 待测（未配置密钥）")
            continue
        if r["status"] == "unreachable":
            log(f"  {r['displayName']:<24} 待测（服务未启动）")
            continue
        c1 = (r["cases"].get("case1_clean_mcu") or {}).get("score") or {}
        c2 = (r["cases"].get("case2_injected") or {}).get("score") or {}
        c3 = (r["cases"].get("case3_555_breathing") or {}).get("score") or {}
        log(f"  {r['displayName']:<24} "
            f"C1零误报={'PASS' if c1.get('zeroFalsePositive') else 'FAIL'}  "
            f"C2检出={c2.get('detectionRate', '—')}  "
            f"C3要点={c3.get('pointHitRate', '—')}  "
            f"{r.get('totalMs', 0)/1000:.1f}s  "
            f"当前标注记录检查={ACCEPTANCE_LABELS[r['acceptance']['state']]}")

    summary = summarize_acceptance(results, cfg, requirements)
    log(f"  模型质量验收：已测 {summary['tested']} 家，通过 {summary['passed']} 家，"
        f"未通过 {summary['failed']} 家，不完整 {summary['incomplete']} 家；未测 {summary['untested']} 家。Oracle 不计入。")
    if not summary["datasetValidated"]:
        log("  基准有效性门禁未通过，不发布模型质量通过。")

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_dir = LOG_ROOT / stamp
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"generatedAt": datetime.now().isoformat(timespec="seconds"),
              "cases": cases, "results": results,
              "acceptanceSummary": summary,
              "datasetValidation": cfg.get("datasetValidation") or {"validated": False}}
    (out_dir / "benchmark_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "run.log").write_text("\n".join(_LINES), encoding="utf-8")
    (LOG_ROOT / "last_run.log").write_text("\n".join(_LINES), encoding="utf-8")
    log(f"\n  报告: {out_dir / 'benchmark_report.json'}")

    if not args.no_write_docs:
        matrix = render_matrix(results, cfg)
        DOCS_MATRIX.parent.mkdir(parents=True, exist_ok=True)
        DOCS_MATRIX.write_text(matrix, encoding="utf-8")
        log(f"  成绩单: {DOCS_MATRIX}")
        if update_readme(matrix):
            log("  README 矩阵已回填")
        else:
            log("  README 未找到 BENCHMARK_MATRIX 标记块，跳过回填")

    tested = [r for r in results if r["status"] != "untested"]
    return 0 if tested else 2


if __name__ == "__main__":
    raise SystemExit(main())
