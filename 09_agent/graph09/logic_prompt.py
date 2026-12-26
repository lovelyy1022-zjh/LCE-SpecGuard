"""Read the controlled graph09 Chinese circuit language, without labels or case IDs."""
import re
from pathlib import Path
import sys

# Support the repository's direct-script runner as well as an installed package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
try:
    from lce_specguard.steady_logic import Inverter, LogicGraph
finally:
    sys.path.pop(0)


_REF = r"[A-Za-z][A-Za-z0-9_]{0,31}"
_NET = r"[A-Za-z0-9_]{1,48}"
_HEADER = re.compile(
    rf"求稳态。(?P<low>{_NET})为低，(?P<high>{_NET}(?:和{_NET})*)为高。"
    r"同名线等电位。每个反相器的Y是对应A的相反电平。"
)
_GATE = re.compile(
    rf"(?P<ref>{_REF})的(?P<n>[1-6])A接(?P<src>{_NET})，(?P=n)Y接(?P<dst>{_NET})"
)
_TARGET = {
    "BME280": re.compile(
        rf"(?P<ref>{_REF}) +BME280处于I2C模式，SDO接(?P<net>{_NET})。"
        r"SDO低时地址0x76，高时0x77。求七位地址。"),
    "TP4056": re.compile(
        rf"(?P<ref>{_REF}) +TP4056的CE接(?P<net>{_NET})。"
        r"CE高时允许充电，低时禁止充电。根据CE求充电使能。"),
    "TLC555": re.compile(
        rf"(?P<ref>{_REF}) +TLC555的RESET接(?P<net>{_NET})，低电平复位强制输出低，"
        r"否则TRIG低于CONT的一半则输出高，THRES高于CONT则输出低。"
        r"TRIG和THRES均为(?P<node>[0-9]{1,9})mV，CONT为(?P<ctrl>[0-9]{1,9})mV。求OUT电平。"),
}
_VOCAB = {"BME280": {"0x76", "0x77"}, "TP4056": {"允许", "禁止"}, "TLC555": {"低", "高"}}


def _reject(reason):
    return dict(status="unknown", answer=None, reason=reason,
                checks=[dict(kind="syntax", valid=False, reason=reason)])


def evaluate(text: str) -> dict:
    """Parse a complete question; no partial guesses on unsupported clauses."""
    if not isinstance(text, str) or not 0 < len(text) <= 65536:
        return _reject("invalid_text")
    text = text.strip()
    header = _HEADER.match(text)
    if header is None:
        return _reject("unsupported_premises")
    high = header["high"].split("和")
    if len(set(high)) != len(high) or header["low"] in high:
        return _reject("ambiguous_rail")
    rails = {header["low"]: 0, **dict.fromkeys(high, 1)}
    circuit, sep, suffix = text[header.end():].partition("用JSON字段answer回答，取值为")
    end = "，仅在无法确定时选未知。"
    if not sep or not suffix.endswith(end):
        return _reject("unsupported_output")
    options = suffix.removesuffix(end).split("、")

    # An empty inverter list has a single extra separator in the printed form.
    clauses = circuit.split("。")
    offset = int(clauses[0] == "")
    gates = []
    for clause in clauses[offset:]:
        gate = _GATE.fullmatch(clause)
        if not gate:
            break
        gates.append(Inverter(gate["ref"], int(gate["n"]), gate["src"], gate["dst"]))
        offset += 1
    target = "。".join(clauses[offset:])
    for part, rule in _TARGET.items():
        match = rule.fullmatch(target)
        if not match:
            continue
        if len(options) != 3 or set(options) != _VOCAB[part] | {"未知"}:
            return _reject("inconsistent_choices")
        sample = {}
        if part == "TLC555":
            sample = dict(node_mv=int(match["node"]), control_mv=int(match["ctrl"]))
        return LogicGraph(rails, gates).evaluate(
            part, match["net"], ref=match["ref"], i2c=part == "BME280", **sample)
    return _reject("unsupported_wiring_or_query")
