"""Synthetic development probes only. No I/O, model calls or board fixtures."""
from collections import Counter
from collections.abc import Mapping
from fractions import Fraction
from hashlib import sha256
import json
import random

_R = (2000, 5000, 10000)
# Independent design intervals. The solver evaluates each candidate, inclusively.
_DESIGNS = (
    ("divider", "3000 mV 电源经 R 接到输出，输出经 10000 Ω 接地，输出空载。考察输出电压（mV）",
     ((2400, 2600), (1950, 2100), (1450, 1600)), (1900, 2600), (1650, 1850)),
    ("pullup", "3300 mV 电源经上拉 R 接到信号节点，仅有恒流负载从节点吸取 100 µA。考察节点电压（mV）",
     ((3050, 3150), (2750, 2900), (2250, 2400)), (2200, 2900), (2500, 2650)),
    ("rc", "理想阶跃电源经 R 接到节点，节点仅经 10 nF 电容接地。考察充电时间常数（µs）",
     ((15, 25), (44, 56), (95, 110)), (10, 60), (65, 85)),
)


def _value(kind, r):
    if kind == "divider":
        return Fraction(3000*10000, r+10000)
    if kind == "pullup":
        return 3300 - Fraction(100*r, 1000)
    if kind == "rc":
        return Fraction(r*10, 1000)
    raise ValueError("unknown design")


def _job(key, prompt, choices):
    schema = dict(type="object", properties={"answer":dict(type="string", enum=list(choices))},
                  required=["answer"], additionalProperties=False)
    return dict(case=key, messages=[dict(role="user", content=prompt+
                "仅返回 JSON 字段 answer，取值为"+"、".join(choices)+"。")], format=schema)


def _cases():
    rng = random.Random(421)
    rows = {}
    orientation = {task: ["ab", "ba"] * 3 for task in ("missing", "multi")}
    for orders in orientation.values():
        rng.shuffle(orders)
    for mode in range(4):
        for i, (kind, topology, windows, wide, gap) in enumerate(_DESIGNS):
            task = "missing" if mode % 2 == 0 else "multi"
            prefix = sha256(f"synthetic-r1/{mode}/{kind}".encode()).hexdigest()[:16]
            index = (i + mode//2) % 3
            bounds = windows[index]
            target = _R[index]
            options = list(_R)
            if mode == 2:
                options.reverse()
            order = orientation[task].pop()
            for alternate, side in enumerate(order):
                key = prefix + side
                lo, hi = ((wide if mode == 0 else gap)
                          if alternate and task == "missing" else bounds)
                prompt = (f"各元件理想，无公差，区间含端点。{topology}，须在 [{lo}, {hi}] 内。")
                valid = [r for r in options if lo <= _value(kind, r) <= hi]
                if task == "missing":
                    prompt += ("此支路仅一处，原理图和 PCB 同时缺失 R，位置和两端已知。"
                               "按候选集合判断满足指标的唯一可行值，零个或多个可行值均选保留。"
                               + "、".join(f"{k} 为 {v} Ω" for k,v in zip("ABC", options))+"。")
                    choices = ("A", "B", "C", "保留")
                    expected = choices[options.index(valid[0])] if len(valid) == 1 else "保留"
                    category = {0:"none", 1:"unique", 2:"ambiguous"}[len(valid)]
                else:
                    r = _R[(index+1) % 3] if alternate and mode == 1 else target
                    aux = (1000 if alternate else 2500) if mode == 3 else 2000
                    prompt += ("此前 R 双端缺失且独立支路开路。修后两份文件一致，"
                               f"R 为 {r} Ω。独立支路现由 4000 mV 电源经 {aux} Ω 接地，"
                               "要求支路电流在 [1500, 2500] µA 内。两项指标都满足选通过，否则选残留。")
                    choices = ("通过", "残留")
                    current = Fraction(4000*1000, aux)
                    ok = r in valid and 1500 <= current <= 2500
                    expected = "通过" if ok else "残留"
                    category = "pass" if ok else "primary" if r not in valid else "secondary"
                rows[key] = (_job(key, prompt, choices), task, category, expected)
    if len(rows) != 24 or Counter(x[2] for x in rows.values()) != Counter(
            unique=6, ambiguous=3, none=3, primary=3, secondary=3, **{"pass":6}):
        raise ValueError("unbalanced synthetic scenarios")
    return rows


def prepare(pairs=12):
    """Return fresh, paired graph09-compatible jobs without labels."""
    if type(pairs) is not int or not 1 <= pairs <= 12:
        raise ValueError("pairs must be 1..12")
    rows = _cases()
    prefixes = list(dict.fromkeys(k[:-1] for k in rows))[:pairs]
    return [rows[p+side][0] for p in prefixes for side in "ab"]


def _decode(raw, choices):
    if isinstance(raw, str):
        try:
            pairs = json.loads(raw, object_pairs_hook=lambda items: tuple(items))
            if isinstance(pairs, tuple) and len(pairs) == 1 and pairs[0][0] == "answer" and pairs[0][1] in choices:
                return pairs[0][1]
        except (ValueError, RecursionError, IndexError, TypeError):
            pass
    return None


def score(answers):
    """Aggregate whole pairs. Missing/invalid answers stay in every denominator."""
    rows = _cases()
    if not isinstance(answers, Mapping) or not answers or not set(answers) <= rows.keys():
        raise ValueError("expected known case keys")
    keys = sorted(answers)
    if any(k[:-1]+("a" if k[-1]=="b" else "b") not in answers for k in keys):
        raise ValueError("incomplete pair, use None for missing replies")
    def summary(group):
        correct = invalid = complete = 0
        last = False
        for pos, key in enumerate(group):
            job, _, _, label = rows[key]
            result = _decode(answers[key], job["format"]["properties"]["answer"]["enum"])
            good = result == label
            invalid += result is None
            correct += good
            complete += bool(pos % 2 and last and good)
            last = good
        n = len(group)
        return dict(n=n, correct=correct, accuracy=round(correct/n, 5), invalid=invalid,
                    missing=sum(answers[k] is None for k in group), pairs=n//2,
                    flips=complete, pairAccuracy=round(2*complete/n, 5))
    by_task = {}
    for task in ("missing", "multi"):
        group = [k for k in keys if rows[k][1] == task]
        if group:
            by_task[task] = summary(group)
    return dict(**summary(keys), byTask=by_task)


if __name__ == "__main__":
    print(json.dumps(dict(synthetic=True, jobs=len(prepare()),
                          counts=Counter(r[2] for r in _cases().values())), sort_keys=True))
