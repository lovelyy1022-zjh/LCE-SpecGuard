"""Independent examples for the graph09 controlled-language adapter."""
import json

import pytest

from logic_prompt import evaluate

RULES = "求稳态。VSS为低，VCC和AUX为高。同名线等电位。每个反相器的Y是对应A的相反电平。"
CE = "ICb TP4056的CE接en。CE高时允许充电，低时禁止充电。根据CE求充电使能。"
ADDR = "P5 BME280处于I2C模式，SDO接bus。SDO低时地址0x76，高时0x77。求七位地址。"
TIMER = ("X4 TLC555的RESET接en，低电平复位强制输出低，否则TRIG低于CONT的一半则输出高，"
         "THRES高于CONT则输出低。TRIG和THRES均为555mV，CONT为1111mV。求OUT电平。")


def prompt(wires, query=CE, choices="允许、禁止、未知"):
    return RULES + wires + "。" + query + "用JSON字段answer回答，取值为" + choices + "，仅在无法确定时选未知。"


def test_swapping_voltage_source_and_choices():
    wire = "INV的4A接VSS，4Y接en"
    high = evaluate(prompt(wire))
    assert high["answer"] == "允许"
    assert high == evaluate(prompt(wire, choices="禁止、允许、未知"))
    assert evaluate(prompt(wire.replace("接VSS", "接AUX")))["answer"] == "禁止"
    assert evaluate(prompt("", CE.replace("接en", "接VSS")))["answer"] == "禁止"


def test_address_tracks_net_and_ignores_order_of_gate_descriptions():
    wires = "A8的2A接link，2Y接bus。A8的6A接VCC，6Y接link"
    result = evaluate(prompt(wires, ADDR, "0x76、0x77、未知"))
    assert result["answer"] == "0x77"
    assert [r["net"] for r in result["checks"]] == ["VCC", "link", "bus", "bus"]
    changed = wires.replace("接VCC", "接VSS")
    assert evaluate(prompt(changed, ADDR, "0x77、0x76、未知"))["answer"] == "0x76"


@pytest.mark.parametrize("source,node,answer", [
    ("VCC", 555, "低"), ("VSS", 555, "高"), ("VSS", 556, None), ("VSS", 1112, "低"),
])
def test_inverted_reset_and_odd_control_voltage(source, node, answer):
    query = TIMER.replace("555mV", f"{node}mV")
    text = prompt(f"U3的1A接{source}，1Y接en", query, "低、高、未知")
    assert evaluate(text)["answer"] == answer


@pytest.mark.parametrize("bad", [
    "", None, "U3的2A接VSS，2Y接en", prompt(""),
    prompt("U3的2A接open，2Y接en"),
    prompt("U3的2A接VSS，1Y接en"),
    prompt("U3的2A接VSS，2Y接en。U4的2A接VCC，2Y接en"),
    prompt("U3的2A接en，2Y接en"),
    prompt("U3的2A接VSS，2Y接en", choices="允许、允许、未知"),
    prompt("U3的2A接VSS，2Y接en").replace("CE高时允许", "CE高时禁止"),
    prompt("U3的2A接VSS，2Y接en") + "另有一个输出接en。",
    prompt("U3的2A接VSS，2Y接en。额外未识别驱动接en"),
    prompt("U3的2A接VSS，2Y接en").replace("VCC和AUX", "VCC和VSS"),
])
def test_does_not_skip_contradictory_or_incomplete_clauses(bad):
    result = evaluate(bad)
    assert result["status"] == "unknown" and result["answer"] is None
    assert result["reason"] and result["checks"]
    json.dumps(result, allow_nan=False)
