"""Reread both trees. No injector, pristine drawing, edit list or prior findings are inputs."""
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"nominal09"), str(HERE.parent)]
from nominal_inputs import check, sha, read, save, obj
from catalogue import fitted
import anchors
from field_facts import library_value
from rated_guard import rated
from joint_scan import marked


def package(left, right):
    a, b = (s.strip().upper() for s in (left, right))
    if a in ("201", "402", "603", "805") and "0"+a == b:
        return True
    if a and a == b:
        return True
    # Only explicit, same-family imperial chip sizes. Never convert metric codes by guessing.
    pat = r"([RC])?[-_]?(0201|0402|0603|0805|1206|1210|1812|2010|2512)"
    x, y = re.fullmatch(pat, a), re.fullmatch(pat, b)
    return bool(x and y and x[2] == y[2] and (not x[1] or not y[1] or x[1] == y[1]))


def numeric(text, kind):
    val = rated(text, kind)
    if val and val[1] is None and 0 <= val[0] <= 10**15:
        return float(val[0])


def evidence(ref, part, element, item, code):
    """Evidence is computed before reading the target's two value attributes."""
    why, facts = [], {}
    if item:
        if set(item["conflicts"]) - {"not_fitted"}:
            why.append("BOM conflict")
        if item["dnp"]:
            why.append("not fitted")
        if element is not None and item["package"] and not package(item["package"], element.get("package", "")):
            why.append("package")
        entry = fitted.catalog().get(fitted.prev.normal(item.get("mpn", "")))
        if entry:
            _, kind, size, value, _ = entry
            if kind != ref[0] or element is not None and not package(size, element.get("package", "")):
                why.append("BOM MPN conflict")
            else:
                facts["catalog"] = float(value)
        if item["q"] is not None and not why:
            facts["bom"] = item["q"]
    if part is not None:
        label = library_value(dict(kind=ref[0], library=part.get("deviceset", "")))
        q = numeric(label, ref[0])
        if q is not None:
            facts["library"] = q
    if code and code["q"] is not None:
        facts["mpn"] = float(code["q"])
    if len(set(facts.values())) > 1:
        why.append("nominals disagree")
    return facts, why


def classify(ref, symbol, element, item, code, blocked):
    facts, why = evidence(ref, symbol, element, item, code)
    fitted_bom = bool(item and not item["dnp"] and not item["conflicts"])
    row = dict(evidence=facts, barriers=why, bom=fitted_bom, state="unknown", isolated=blocked,
               alarm=None, target=None)
    if symbol is None or element is None:
        if symbol is None and element is None and fitted_bom:
            row.update(state="missing", alarm="lost:"+ref)
        else:
            row.update(state="single" if fitted_bom else "absent")
        return row
    a, b = [numeric(p.get("value", ""), ref[0]) for p in (symbol, element)]
    exact = next(iter(facts.values()), None) if not why else None
    if why:
        row["state"] = "dnp" if why == ["not fitted"] else "conflict"
    elif a is None or b is None:
        row["state"] = "unreadable"
    elif a != b:
        row.update(state="split", alarm="value:"+ref)
        if not blocked and exact == a:
            row["target"] = symbol.get("value")
    elif exact is not None and exact == a:
        row["state"] = "matched"
    elif exact is not None:
        row["state"] = "mismatch"
        if "bom" in facts or len(facts) >= 2:
            row["alarm"] = "common:"+ref
            if not blocked and exact > 0:
                value = marked(Fraction(str(exact)), ref[0])
                if numeric(value, ref[0]) == exact:
                    row["target"] = value
    return row


def scan(pair, bom):
    raw = anchors.parse_pair(pair)
    doc = anchors.electrical_data(raw)
    parts, elements, signals, expected, observed, _ = anchors.connectivity(doc)
    codes = fitted.inspect(pair)
    by_ref, bad, disputed = defaultdict(set), set(), set()
    opens, alerts = {}, set()
    for key in sorted(expected.keys() | observed.keys()):
        ref, pad = key
        net = expected.get(key)
        actual = [name for name, _ in observed.get(key, [])]
        by_ref[ref].update(actual)
        if net:
            by_ref[ref].add(net)
        if ref not in elements or net is None or actual != [net]:
            bad.add(ref)
            disputed.update(actual)
            if net:
                disputed.add(net)
            if ref in elements and net and not actual:
                site = f"open:{ref}.{pad}"
                alerts.add(site)
                if net in signals and re.fullmatch(r"[RC]\d+", ref) and "." not in pad:
                    opens[site] = net
    rows, values = {}, {}
    holds = {"pin disagreement"} if bad else set()
    for ref in sorted(elements.keys() | parts.keys() | bom.keys()):
        item = bom.get(ref)
        if not re.fullmatch(r"[RC]\d+[A-Za-z]?", ref):
            rows[ref] = dict(state="other", paired=ref in parts and ref in elements,
                             bom=bool(item and not item["conflicts"] and not item["dnp"]))
            if item and not item["conflicts"] and not item["dnp"] and ref not in elements:
                holds.add("unresolved BOM population")
            continue
        row = rows[ref] = classify(ref, parts.get(ref), elements.get(ref), item, codes.get(ref),
                                    bool(disputed & by_ref[ref]) or ref in bad)
        if row["alarm"]:
            alerts.add(row["alarm"])
            if row["target"]:
                values[row["alarm"]] = row["target"]
        if row["state"] not in {"matched", "dnp", "absent"}:
            holds.add(row["state"])
    return dict(rows=rows, alerts=sorted(alerts), holds=sorted(holds), opens=opens, values=values,
                pins=len(expected.keys() | observed.keys()), bad=sorted(bad),
                counts=dict(Counter(r["state"] for r in rows.values())))


def inventory(record):
    rows = record["rows"]
    passive = [r for r in rows.values() if r["state"] not in ("other", "absent")]
    return dict(positions=len(rows), pins=record["pins"], passives=len(passive),
                fitted=sum(r["bom"] for r in passive), matched=sum(r["state"] == "matched" for r in passive),
                numeric=sum("bom" in r["evidence"] for r in passive),
                states=record["counts"])
