"""Independent R/C coverage gates. Positive confirmation requires both drawings and a BOM."""
from collections import Counter, defaultdict
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent/"staged09"), str(HERE.parent/"staged_extra09")]
from position_scan import scan, anchors, check, package, inventory
from staged_repair import read, stamp, obj, save, sha, gate


def exact_text(ref, row, item, part, element, pads):
    """A special marking can confirm an unchanged component, never authorize editing it."""
    from advance09.assembly import bom
    if (not item or item["conflicts"] or item["dnp"] or row["barriers"] or row["isolated"] or
            part is None or element is None or not item["package"] or
            not package(item["package"], element.get("package", ""))):
        return
    label = item["label"].strip()
    if not label or any(n.get("value", "").strip() != label for n in (part, element)):
        return
    if item.get("role") == "trimmer":
        if (len(pads) == 3 and len(set(pads.values())) >= 2 and item.get("trimmer") and
                label.upper() == item["trimmer"].upper() and ref.startswith("R")
                and not row["evidence"]):
            return "trimmer"
        return
    if len(pads) != 2 or len(set(pads.values())) != 2:
        return
    q, voltage, tolerance = bom.rated(ref[0], label)
    if (q is None or q != item["q"] or q <= 0 or set(row["evidence"].values()) != {q} or
            item.get("voltage") != voltage or item.get("tolerance") != tolerance):
        return
    return "rated" if voltage is not None or tolerance is not None else "literal"


def inspect(pair, bill):
    result = scan(pair, bill)
    rows = result["rows"]
    # Reconcile only typed unresolved values, never discard a pin, package or model conflict.
    candidates = [ref for ref, row in rows.items() if row["state"] in ("unreadable", "unknown")]
    if candidates:
        doc = anchors.electrical_data(anchors.parse_pair(pair))
        parts, elements, _, wanted, actual, _ = anchors.connectivity(doc)
        pins = defaultdict(dict)
        for (ref, pad), net in wanted.items():
            if [n for n, _ in actual.get((ref, pad), ())] == [net]:
                pins[ref][pad] = net
        for ref in candidates:
            row = rows[ref]
            basis = exact_text(ref, row, bill.get(ref), parts.get(ref), elements.get(ref), pins[ref])
            if basis:
                row.update(state="matched", verifiedLiteral=basis)
        counts = Counter(row["state"] for row in rows.values())
        result["counts"] = dict(counts)
        result["holds"] = [s for s in result["holds"] if s not in ("unreadable", "unknown") or counts[s]]
    result["literal"] = {r: v["verifiedLiteral"] for r, v in rows.items() if "verifiedLiteral" in v}
    return result


def untouched(pair, result, bill, edits):
    """Every positive dual marking needs external support, not merely agreement of its two copies."""
    reasons = set()
    changed = {s.split(":", 1)[1].split(".")[0] for s in edits}
    doc = anchors.parse_pair(pair)
    parts = {x.get("name"): x for x in doc["sch"].findall(".//parts/part")}
    elements = {x.get("name"): x for x in doc["brd"].findall(".//elements/element")}
    for ref, row in result["rows"].items():
        if row["state"] == "other":
            continue
        if (ref in parts) != (ref in elements):
            reasons.add("one-sided population")
        if row["state"] == "matched" and not (
                "bom" in row["evidence"] or row.get("verifiedLiteral") or
                "catalog" in row["evidence"] and "mpn" in row["evidence"]):
            reasons.add("no independent value")
        if ref in changed and row["state"] != "matched":
            reasons.add("unsupported target")
        if row["state"] == "dnp" and ref in changed:
            reasons.add("unfitted target")
        if ref in changed and (ref not in bill or bill[ref]["conflicts"]):
            reasons.add("unverified assembly identity")
    return reasons
