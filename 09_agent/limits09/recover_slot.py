"""Post-score development experiment: reconstruct one unpopulated ISP reset pull-up.

Run propose on a directory of damaged EAGLE pairs. Grade separately on the
frozen run only after proposals are sealed. Never publish a preview as a repair.
With the same Python path as limit_inputs.py, use a fresh output folder:
    python recover_slot.py propose RUN/inbox OUT
    python recover_slot.py grade RUN OUT
The released-high and asserted-low budgets are hypotheses. Several E12
values can work. The selected value depends on the margins assumed here.
"""
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import argparse
import json
import math
import re

from limit_inputs import analyze, read
from joint_scan import gate, check_pair, resolve
from reaudit import verify_delta
import vacancy
from fresh_limits import clue


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(raw):
    return sha256(raw).hexdigest()


def emit(path, record):
    raw = json.dumps(record, sort_keys=True, ensure_ascii=True, allow_nan=False).encode()
    with path.open("xb") as f:
        f.write(raw)
    return digest(raw)


def power(net):
    m = re.fullmatch(r"\+?([0-9]+(?:\.[0-9]+)?)V([0-9]*)", net.upper())
    if not m or ("." in m[1] and m[2]):
        return None
    v = float(m[1] + ("." + m[2] if m[2] else ""))
    return v if 1.8 <= v <= 5.5 else None


def reset_bus(devices, rail, reset):
    """Require a common active-low reset, ground, supply and three *distinct*
    programming lines connecting a controller to a physical header.
    """
    aux = ("MOSI", "MISO", "SCK")
    for _, _, pins in devices:
        by_pin = {p.upper(): n for p, n in pins}
        if not any(p in ("RESET", "RST", "NRESET", "NRST", "!RESET", "/RESET")
                   and n == reset for p, n in by_pin.items()):
            continue
        if not any(p in ("VCC", "VDD") and n == rail for p, n in by_pin.items()):
            continue
        grounds = {n for p, n in by_pin.items() if p in ("GND", "VSS") and vacancy.ground(n)}
        lines = [{n for p, n in by_pin.items() if k in p} for k in aux]
        if not grounds or any(len(n) != 1 for n in lines):
            continue
        signals = {rail, reset}.union(*lines)
        if len(signals) != 5 or signals.intersection(grounds):
            continue
        for name, _, header in devices:
            if not re.search("PINHD|PIN_HEADER|CONN|ISP|SPI_PRG|HEADER", name.upper()):
                continue
            linked = {n for p, n in header if p.isdecimal()}
            if signals <= linked and grounds.intersection(linked):
                return True
    return False


def estimate(volts, sink_ma=1.0, leakage_ua=25.0, fraction_high=.9):
    """Explicit design budgets, NOT measurements or a vendor specification.

    Equalize the worst normalized load for programmer asserted-low current
    and released-high leakage. Use the E12 value with the best smaller margin.
    """
    require(all(math.isfinite(x) and x > 0 for x in (volts, sink_ma, leakage_ua, fraction_high))
            and fraction_high < 1, "invalid budgets")
    low = 1000 * volts / sink_ma
    high = (1 - fraction_high) * volts * 1e6 / leakage_ua
    candidates = []
    for p in (10, 100, 1000, 10000):
        for m in (10, 12, 15, 18, 22, 27, 33, 39, 47, 56, 68, 82):
            ohms = p * m
            margin = min(ohms / low, high / ohms)
            if margin >= 1 - 1e-12:
                candidates.append(dict(ohms=ohms, margin=round(margin, 8),
                                       sinkMA=1000 * volts / ohms,
                                       releasedV=volts - leakage_ua * ohms * 1e-6))
    candidates.sort(key=lambda x: -x["margin"])
    unique = candidates and (len(candidates) == 1 or candidates[0]["margin"] > candidates[1]["margin"])
    return dict(railV=volts, sinkLimitMA=sink_ma, leakageUA=leakage_ua, highFraction=fraction_high,
                lowOhms=round(low, 6), highOhms=round(high, 6), alternatives=candidates,
                chosen=candidates[0]["ohms"] if unique else None)


def anonymous(doc):
    # Temporary ref per equivalence.py contract. Never guess the old designator.
    used = {obj.attrib["name"] for ext, tag in [("sch", "part"), ("brd", "element")]
            for obj in doc[ext].iter(tag)}
    return next(("R" + str(i) for i in range(90001, 100000) if "R" + str(i) not in used), None)


def infer(data):
    # Fast structural prefilter only. No report, file path, reference answer,
    # historical BOM, peer value, project ID or model response enters this function.
    raw = data["sch"].upper()
    if not all(token in raw for token in (b"MOSI", b"MISO", b"SCK")):
        return None, "no SPI pin names"
    facts, parts, doc = analyze(data)
    if any(r.startswith("R") for r in parts):
        return None, "installed resistor"
    if any(p["ambiguous"] or p["sch"] != p["pcb"] or
           any(nets != [net] for net, nets in p["pads"].values()) for p in parts.values()):
        return None, "other unresolved edits"
    slots = vacancy.slots(doc)
    if len(slots) != 1 or slots[0]["kind"] != "R":
        return None, "no unique resistor landing"
    slot = slots[0]
    if slot.get("fixed") or any(clue("R", name) for name in slot["model"] + (slot["pkg"],)):
        return None, "embedded value"
    scans = [s for s in vacancy.scan(data) if s["block"]]
    if len(scans) != 1 or not scans[0]["slot"] or not scans[0]["alarm"]:
        return None, "unconfirmed gap"
    audit = scans[0]
    where = audit["slot"]
    if (audit["ref"] != slot["ref"] or tuple(where["brd"]) != slot["t"]
            or tuple(where["sch"]) != slot["center"] or sorted(slot["nets"]) != sorted(audit["nets"])
            or "2 route leaves" not in audit["evidence"]):
        return None, "insufficient terminal evidence"
    rails = [net for net in slot["nets"] if power(net)]
    if len(rails) != 1 or len(set(slot["nets"])) != 2:
        return None, "no unique supply"
    rail = rails[0]
    reset = next(net for net in slot["nets"] if net != rail)
    if not reset_bus(facts["devices"], rail, reset):
        return None, "missing programming interface"
    design = estimate(power(rail))
    if not design["chosen"]:
        return None, "ambiguous electrical budget"
    free = anonymous(doc)
    if not free:
        return None, "no anonymous designator"
    slot = dict(slot, ref=free)
    added = resolve([slot], Fraction(design["chosen"]))
    if added is None:
        return None, "insertion conflict"
    # Reuse embedded symbol/footprint definitions. The selected geometry anchors
    # both sides, and all unrelated elements must survive an independent reread.
    edited = gate.assemble(doc, {}, added)
    notes = dict(role="programming reset pull-up", evidence=audit["evidence"], budget=design,
                 ref=slot["ref"], sch=slot["center"], pcb=slot["t"], package=slot["pkg"],
                 sensitivity=[estimate(power(rail), sink_ma=v)["chosen"] for v in (.5, 1, 2)])
    return (edited, notes), "proposed"


def propose(inbox, folder):
    folder.mkdir(parents=True, exist_ok=False)
    records = {}
    for path in sorted(inbox.iterdir()):
        require(path.is_dir() and re.fullmatch("[0-9a-f]{24}", path.name), "invalid damaged input")
        data = read(path)
        proposal, reason = infer(data)
        row = dict(reason=reason, inputHashes={k: digest(v) for k, v in data.items()})
        if proposal:
            edited, note = proposal
            saved = gate.snapshot(folder / path.name, edited)
            check = check_pair(data, saved, {}, note["ref"])
            rejects = verify_delta(data, saved, ["lost:" + note["ref"]])
            row.update(notes=note, inverse=check, delta=rejects, accepted=bool(check["ok"] and not rejects),
                       files={k: digest(v) for k, v in saved.items()})
        records[path.name] = row
    signature = emit(folder / "proposals.json", records)
    with (folder / "seal.txt").open("x") as stream:
        stream.write(signature)
    print("examined", len(records), "proposed", sum("files" in r for r in records.values()),
          "checked", sum(bool(r.get("accepted")) for r in records.values()), signature)


def grade(root, folder):
    from field09 import blind
    from equivalence import assess
    raw = (folder / "proposals.json").read_bytes()
    require((folder / "seal.txt").read_text() == digest(raw), "proposal seal")
    proposals = json.loads(raw)
    require(all(re.fullmatch('[0-9a-f]{24}', key) for key in proposals), 'invalid case key')
    # Refuse modified preview bytes before accessing any reference or injection.
    saved = {k: blind._seal_read(folder / k, v["files"]) for k, v in proposals.items() if "files" in v}
    manifest = (root / "truth/manifest.json").read_bytes()
    require(digest(manifest) == json.loads((root / "freeze.json").read_bytes())["seal"], "input seal")
    labels = json.loads(manifest)
    require(set(labels["cases"]) == set(proposals), "case inventory")
    stats = dict(seal=digest(raw), examined=len(proposals), cases=[])
    for key, proposal in proposals.items():
        case = labels["cases"][key]
        require(case["files"] == proposal["inputHashes"], "input identity")
        if key not in saved:
            continue
        origin = case["origin"]
        gold = blind._seal_read(root / "truth/originals" / origin, labels["originals"][origin])
        decision = assess(gold, saved[key], case["sites"])
        stats["cases"].append(dict(id=key, board=case["board"], kind=case["kind"],
                                  accepted=proposal["accepted"], **decision))
    emit(folder / "score.json", stats)
    print(stats)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("mode", choices=("propose", "grade"))
    p.add_argument("input", type=Path)
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    (propose if args.mode == "propose" else grade)(args.input, args.folder)
