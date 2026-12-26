"""Ideal branch arithmetic with an independent specification and contact evidence.

verify({branch_id: spec}, observations) checks the whole declared inventory.
Each observation is {id, resistance, connections}. Connections map 'R' and the
second element (lower, load, capacitor) to pairs of actual net names. A current
sink's endpoints are ordered from output to return. A spec declares the
expected nodes in source, output, return order (omit output for series),
kind, unit, inclusive range in that unit, and the following known parameters:

    divider: supply, lower       pullup: supply, load
    rc: capacitor                series: supply

Quantities are strings like '3.3 V', '4.7 kΩ' or {value: '10', unit: 'nF'}.
Use integers or decimal strings, never binary floats. Results carry exact
rational strings. Input evidence concerns ideal equivalent circuits only.
"""
from collections import Counter
from collections.abc import Mapping
from fractions import Fraction
import re

_UNITS = {
    "V": ("voltage", 1), "mV": ("voltage", 1000), "uV": ("voltage", 10**6),
    "A": ("current", 1), "mA": ("current", 1000), "uA": ("current", 10**6),
    "nA": ("current", 10**9),
    "F": ("capacitance", 1), "mF": ("capacitance", 1000),
    "uF": ("capacitance", 10**6), "nF": ("capacitance", 10**9),
    "pF": ("capacitance", 10**12),
    "s": ("time", 1), "ms": ("time", 1000), "us": ("time", 10**6),
    "ns": ("time", 10**9),
    "Ω": ("resistance", 1), "kΩ": ("resistance", Fraction(1, 1000)),
    "MΩ": ("resistance", Fraction(1, 10**6)),
}
_TOPOLOGY = {
    "divider": ("voltage", "lower"), "pullup": ("voltage", "load"),
    "rc": ("time", "capacitor"), "series": ("current", None),
}
_DECIMAL = r"[0-9]{1,24}(?:\.[0-9]{1,24})?"


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _name(s):
    return isinstance(s, str) and bool(s) and s == s.strip() and s.isprintable()


def _number(value):
    _require(type(value) in (str, int) and re.fullmatch(_DECIMAL, str(value)),
             "expected a nonnegative decimal or integer")
    return Fraction(value)


def _scale(unit, dimension):
    _require(isinstance(unit, str), "missing unit")
    unit = unit.replace("μ", "u").replace("µ", "u").replace("ohm", "Ω")
    _require(unit in _UNITS and _UNITS[unit][0] == dimension, "incompatible unit")
    return _UNITS[unit][1]


def _quantity(raw, dimension):
    if isinstance(raw, Mapping) and set(raw) == {"value", "unit"}:
        value, unit = raw["value"], raw["unit"]
    else:
        match = isinstance(raw, str) and re.fullmatch(f"({_DECIMAL}) *([^ ]+)", raw)
        _require(match, "expected a quantity with a unit")
        value, unit = match.groups()
    q = _number(value) / _scale(unit, dimension)
    _require(q > 0, "nonpositive component or supply parameter")
    return q


def _contacts(nodes, edges, secondary):
    _require(isinstance(nodes, (list, tuple)) and len(nodes) == (3 if secondary else 2)
             and all(map(_name, nodes)) and len(set(nodes)) == len(nodes), "invalid endpoints")
    required = {"R": nodes[:2]}
    if secondary:
        required[secondary] = nodes[1:]
    _require(isinstance(edges, Mapping) and set(edges) == set(required),
             "incomplete or extra component contacts")
    for name, endpoints in required.items():
        pins = edges[name]
        _require(isinstance(pins, (list, tuple)) and len(pins) == 2 and all(map(_name, pins)),
                 "missing terminal")
        _require(tuple(pins) == tuple(endpoints) if name == "load" else set(pins) == set(endpoints),
                 "terminal net mismatch")


def _unknown(reason, branch=None):
    return {"branch": branch, "status": "unknown", "value": None, "unit": None,
            "range": None, "pass": None, "reason": reason}


def check_branch(spec, observation):
    """One exact calculation. Unknown contacts, units or physics cannot pass."""
    name = observation.get("id") if isinstance(observation, Mapping) else None
    if not _name(name):
        return _unknown("invalid branch ID")
    try:
        _require(set(observation) == {"id", "resistance", "connections"}, "incomplete observation")
        _require(isinstance(spec, Mapping) and isinstance(spec.get("kind"), str)
                 and spec["kind"] in _TOPOLOGY, "unsupported branch")
        kind = spec["kind"]
        dimension, second = _TOPOLOGY[kind]
        fields = {"kind", "nodes", "range", "unit"}
        if second:
            fields.add(second)
        if kind != "rc":
            fields.add("supply")
        _require(set(spec) == fields, "incomplete or unknown specification")
        _contacts(spec["nodes"], observation["connections"], second)
        limits = spec["range"]
        _require(isinstance(limits, (list, tuple)) and len(limits) == 2, "missing interval")
        lo, hi = map(_number, limits)
        _require(lo <= hi, "reversed interval")
        factor = _scale(spec["unit"], dimension)
        r = _quantity(observation["resistance"], "resistance")
        if kind == "rc":
            y = r * _quantity(spec["capacitor"], "capacitance")
        else:
            v = _quantity(spec["supply"], "voltage")
            if kind == "divider":
                low = _quantity(spec["lower"], "resistance")
                y = v * low / (r + low)
            elif kind == "pullup":
                y = v - r * _quantity(spec["load"], "current")
                _require(y >= 0, "sink requires a negative node voltage")
            else:
                y = v / r
        y *= factor
        return {"branch": name, "status": "resolved", "value": str(y),
                "unit": spec["unit"], "range": [str(lo), str(hi)], "pass": lo <= y <= hi}
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        return _unknown(str(exc), name)


def _report(rows):
    valid = all(row["status"] == "resolved" for row in rows)
    return {"status": "resolved" if valid else "unknown", "checks": rows,
            "pass": valid and all(row["pass"] for row in rows)}


def verify(expected, branches):
    """Require an exact inventory match. A partial list or extra branch is not evidence of success."""
    if not isinstance(expected, Mapping) or not expected or not all(map(_name, expected)):
        return _report([_unknown("invalid required inventory")])
    if not isinstance(branches, (list, tuple)):
        return _report([_unknown("missing observations")])
    counts = Counter(b["id"] for b in branches if isinstance(b, Mapping) and _name(b.get("id")))
    rows = []
    for b in branches:
        key = b.get("id") if isinstance(b, Mapping) else None
        if not _name(key):
            rows.append(_unknown("invalid branch ID"))
        elif counts[key] > 1:
            rows.append(_unknown("duplicate branch", key))
        elif key not in expected:
            rows.append(_unknown("undeclared branch", key))
        else:
            rows.append(check_branch(expected[key], b))
    rows.extend(_unknown("uncovered branch", k) for k in expected if not counts[k])
    return _report(rows)


def recommend(spec, connections, candidates):
    """Evaluate all {id, resistance} choices at the declared terminals; never authorize a repair."""
    if (not isinstance(candidates, (list, tuple)) or not candidates or
            not all(isinstance(c, Mapping) and set(c) == {"id", "resistance"}
                    and _name(c["id"]) for c in candidates)):
        return dict(status="unknown", recommendation=None, checks=[_unknown("invalid candidate list")])
    result = verify({c["id"]: spec for c in candidates},
                    [dict(c, connections=connections) for c in candidates])
    for row in result["checks"]:
        row["candidate"] = row.pop("branch")
    ok = [row["candidate"] for row in result["checks"] if row["pass"]]
    choice = ok[0] if result["status"] == "resolved" and len(ok) == 1 else None
    return dict(status=result["status"], checks=result["checks"], recommendation=choice)
