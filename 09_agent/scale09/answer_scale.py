"""Decode by meaning, never by the order of a multiple-choice list."""

STATES = {
    "out": {"低": "low", "高": "high"},
    "address": {"0x76": "0x76", "0x77": "0x77"},
    "ce": {"禁止": "disabled", "允许": "enabled"},
}


def state_for(task, answer):
    if not isinstance(task, str) or task not in STATES or not isinstance(answer, str):
        return "invalid"
    return "unknown" if answer == "未知" else STATES[task].get(answer, "invalid")
