"""Target-blind nominal proof for an installed or tentatively inserted R/C.

Only specified device topology or consistent, package-bound ordering codes
can close the hypothesis space. This is not a placement or release decision.
"""
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
from xml.etree.ElementTree import ParseError
import re

from branch_inputs import analyze
from circuit_pair import channels
import device_limits as dl
from parameter import profile, fits
from rated_guard import rated


# Supported subsets only. A number in a part name, package, distributor SKU
# or voltage field is not a nominal. See nominal.md for the manufacturer keys.
_SIZE = r"(0201|0402|0603|0805|1206|1210)"
_RES = r"(\d{1,3}[RKM]\d{0,3})"
_CAP = r"([1-9]\d[0-7]|\dR\d)"
_CODES = (
    ("R", "Yageo RC", r"YAGEO(?: \(PHYCOMP\))?", "RC"+_SIZE+r"[FJ]R-07"+_RES+"L"),
    ("R", "Vishay CRCW", r"VISHAY(?: DRALORIC)?", "CRCW"+_SIZE+_RES+r"[FJ][KN]E[AD]"),
    ("R", "TE CRGH", r"TE CONNECTIVITY|NEOHM", "CRGH"+_SIZE+r"[FJ]"+_RES),
    ("C", "Vishay VJ", r"VISHAY(?: VITRAMON)?", "VJ"+_SIZE+r"[AYG]"+_CAP+
     r"[CDFGJKM]X[A-Z0-9]A[CDFRT](?:[A-Z0-9]{2})?"),
    ("C", "TDK C", r"TDK(?: CORPORATION)?", r"C(1005|1608|2012|3216|3225)"
     r"(?:X5R|X7R|C0G|NP0)(?:0J|1[A-Z]|2[A-Z])"+_CAP+r"[CDFGJKM]\d{3}[AB][A-Z]"),
    ("C", "Murata GRM", r"MURATA(?: ELECTRONICS)?", r"GRM(15|18|21|31)[0-9A-Z]"
     r"(?:R7|R6|C8|5C|C7)(?:0J|1[A-Z]|2[A-Z])"+_CAP+r"[CDFGJKM][0-9A-Z]{3}[DL]?"),
    ("C", "Samsung CL", r"SAMSUNG(?: ELECTRO-MECHANICS)?", r"CL(05|10|21|31)[ABC]"+
     _CAP+r"[CDFGJKM][A-Z][0-9A-Z]NNN[CDE]"),
    ("C", "Yageo CC", r"YAGEO(?: \(PHYCOMP\))?", "CC"+_SIZE+r"[JKM]R(?:X7R|X5R)"
     r"[0-9A-Z]BB"+_CAP),
    ("R", "Panasonic ERJ", r"PANASONIC(?: INDUSTRY)?", r"ERJ-?(2|3|6|8)E[KN]F([1-9]\d{2}[0-6])V"),
)
_SIZES = {"TDK C":("1005","1608","2012","3216","3225"), "Murata GRM":("15","18","21","31"),
          "Samsung CL":("05","10","21","31"), "Panasonic ERJ":("2","3","6","8")}


def _decode(kind, maker, code):
    for target, family, company, pattern in _CODES:
        if target != kind or not re.fullmatch(company, maker):
            continue
        match = re.fullmatch(pattern, code)
        if not match:
            continue
        case, digit = match.groups()
        if family in _SIZES:
            case = ("0402","0603","0805","1206","1210")[_SIZES[family].index(case)]
        if family == "Panasonic ERJ":
            q = int(digit[:3])*10**int(digit[3])
        elif kind == "R":
            if len(digit) > 4 or (family == "Vishay CRCW" and len(digit) != 4):
                return None
            unit = re.search("[RKM]", digit)[0]
            q = Fraction(digit.replace(unit, ".")) * {"R":1, "K":1000, "M":1000000}[unit]
        else:
            q = (Fraction(digit.replace("R", ".")) if "R" in digit
                 else int(digit[:2])*10**int(digit[2]))
        if q > 0:
            return family, case, float(q)
    return None


def _attribute(obj, keys):
    values = set()
    for item in obj.findall("attribute"):
        name = re.sub(r"[\s._-]", "", item.get("name", "").upper())
        value = item.get("value", "").strip().upper()
        if name in keys and value not in {"", "N/A", "NONE", "UNKNOWN", "-"}:
            values.add(value)
    return values


def _index(doc, devices):
    """Create name indexes once. Duplicate names never shadow one another."""
    objects = {}
    for root in doc.values():
        for path in (".//parts/part", ".//elements/element", ".//libraries/library"):
            objects[root,path] = root.findall(path)
        for lib in objects[root,".//libraries/library"]:
            for path in ("devicesets/deviceset", "packages/package"):
                objects[lib,path] = lib.findall(path)
            for group in objects[lib,"devicesets/deviceset"]:
                objects[group,"devices/device"] = group.findall("devices/device")
                for device in objects[group,"devices/device"]:
                    objects[device,"technologies/technology"] = device.findall("technologies/technology")
    lookup = {}
    for key, nodes in objects.items():
        by_name = {}
        for node in nodes:
            name = node.get("name", "")
            by_name[name] = node if name not in by_name else None
        lookup[key] = by_name
    ports = defaultdict(list)
    for chip in devices:
        for net in {n for _,n in chip[2]}:
            ports[net].append(chip)
    return lookup, dict(ports)


def _identity(doc, ref, p, index):
    """One logical and physical instance, one actual technology, one package."""
    def _one(obj, path, name):
        answer = index[obj,path].get(name)
        if answer is None:
            raise ValueError("ambiguous device binding")
        return answer

    sch, pcb = doc["sch"], doc["brd"]
    part = _one(sch, ".//parts/part", ref)
    element = _one(pcb, ".//elements/element", ref)
    lib = part.get("library")
    if not lib or lib != element.get("library") or part.findall("variant"):
        raise ValueError("unbound library or population variant")
    model = _one(sch, ".//libraries/library", lib)
    group = _one(model, "devicesets/deviceset", part.get("deviceset"))
    device = _one(group, "devices/device", part.get("device", ""))
    pkg = p["pkg"]
    if not pkg or device.get("package") != pkg:
        raise ValueError("package substitution")
    footprint = _one(_one(pcb, ".//libraries/library", lib), "packages/package", pkg)
    lands = [x.get("name") for x in footprint if x.tag in ("pad","smd")]
    if len(lands) != 2 or set(lands) != set(p["pads"]):
        raise ValueError("unbound package pins")
    entries = [part, element]
    if index[device,"technologies/technology"]:
        entries.append(_one(device, "technologies/technology", part.get("technology", "")))
    elif part.get("technology"):
        raise ValueError("unknown technology")
    if any(x.get("populate") == "no" for x in entries):
        raise ValueError("population disabled")
    return entries


def _markings(nodes, p, offer):
    codes = [_attribute(o, {"MPN","MFG#","MANUFACTURERPARTNUMBER","MANUFACTURERPART#",
                            "MFRPARTNUMBER","MFPN","MANUFACTURERPARTNO"}) for o in nodes]
    makers = [_attribute(o, {"MF","MFR","MFG","MANUFACTURER"}) for o in nodes]
    if not any(codes):
        return None
    if len(set.union(*codes)) != 1 or len(set.union(*makers)) > 1:
        return "conflicting part identities"
    if not any(makers):
        return None
    family = _decode(p["kind"], next(iter(set.union(*makers))), next(iter(set.union(*codes))))
    if not family:
        return None
    series, size, q = family
    shape = re.fullmatch(p["kind"]+r"?(\d{4})(?:[-_](?:RES|CAP))?", p["pkg"].upper())
    if not shape or shape[1] != size:
        return "ordering code and package disagree"
    # A library default alone is not evidence of assembly. Never count a
    # duplicated field as two independent votes.
    confirmed = all(codes[:2]) and all(makers[:2])
    offer(q, series + (" paired MPN" if confirmed else " unconfirmed MPN"), confirmed)
    return None


def _timer(ports, parts, ref, p):
    """Only a capacitor directly across a dedicated LM5069 TIMER and GND."""
    if p["kind"] != "C":
        return False
    for net in sorted(dl.wires(p)):
        if dl.ground(net) or len(ports.get(net, ())) != 1:
            continue
        model, mark, pins = ports[net][0]
        if not re.fullmatch(r"LM5069(?:MM)?(?:-[12])?", model.upper()):
            continue
        if mark and not re.fullmatch(r"LM5069(?:MM)?(?:-[12])?", mark.upper()):
            continue
        timer = dl._pin(pins, "TIMER")
        gnd = dl._pin(pins, "GND")
        if not timer or not gnd or dl.wires(p) != {timer, gnd} or not dl.ground(gnd):
            continue
        if (timer == net and sum(n == timer for _, n in pins) == 1
                and not any(timer in dl.wires(peer) for r, peer in parts.items() if r != ref)):
            return True
    return False


def _usb_pair(facts, parts, ref, nets, disputed):
    """The opposite lane must run to the same cable connector and controller."""
    devices = facts["devices"]
    for model, mark, pins in devices:
        if not dl._models(model, mark, r"RP2040(?:[-_]QFN56)?"):
            continue
        dp, dm = (dl._pin(pins, pin) for pin in ("USB_DP", "USB_DM"))
        for name, _, ports in devices:
            if "USB" not in name.upper():
                continue
            cp = dl._pin(ports, "D+", "DP", "USB_DP", "D_P")
            cm = dl._pin(ports, "D-", "DM", "USB_DM", "D_N")
            terminals = {dp, dm, cp, cm}
            if len(terminals) != 4 or not all(terminals) or terminals & disputed:
                continue
            if set(nets) not in ({dp, cp}, {dm, cm}):
                continue
            other = terminals - set(nets)
            neighbors = [p for r,p in parts.items() if r != ref and dl.wires(p) & terminals]
            if len(neighbors) != 1:
                continue
            mate = neighbors[0]
            if mate["kind"] != "R" or not dl.joined(mate) or dl.wires(mate) != other:
                continue
            if any(row.get("supported") and row.get("nominal") == 27
                   for row in dl.rules(facts, {ref:parts[ref]}, ref, "R", sorted(other))):
                return True
    return False


def _hints(offer, ref, kind, wide, trials):
    w = (wide or {}).get(ref) or {}
    if w.get("valid"):
        offer(w.get("estimate"), "masked estimate")
    for trial in trials or ():
        if trial.get("ref") != ref:
            continue
        for vote in trial.get("votes", ()):
            si = vote.get("si")
            if isinstance(si, (int, float)) and not isinstance(si, bool):
                offer(si * (1 if kind == "R" else 10**12), "alternative prediction")


def _decision(facts, parts, doc, disputed, index, ports, ref, wide, trials):
    actual = parts[ref]
    if not dl.joined(actual):
        raise ValueError("broken target connectivity")
    # No target VALUE or library label enters functional reasoning. Generated
    # refs and matched missing-slot predictions cannot self-attest via copy.
    p = dict(actual, sch="", pcb="", library="")
    peers = {**parts, ref:p}
    kind = p["kind"]
    board = {"devices":facts["devices"]}
    nodes = _identity(doc, ref, p, index)
    nets = sorted(dl.wires(p))
    missing = bool(re.fullmatch(r"[RC]9\d{4}", ref) or
                   any(t.get("ref") == ref and t.get("missing") for t in trials))
    support = defaultdict(set)
    hard = set()

    def offer(value, label, decisive=False):
        if isinstance(value, bool) or not isinstance(value, (int, float, Fraction)):
            return
        if not 0 < value <= 10**15:
            return
        q = float("%.12g" % value)
        support[q].add(label)
        if decisive:
            hard.add(q)

    blocked = None if missing else _markings(nodes, p, offer)
    if blocked:
        raise ValueError(blocked)
    _hints(offer, ref, kind, wide, trials)
    window = profile(board, peers, ref, p)
    offer(window.get("target"), "inverse operating goal")
    connected = not disputed.intersection(nets)
    timer = connected and _timer(ports, peers, ref, p)
    if connected:
        for mode, q, _ in channels(board, peers, ref, p):
            offer(q, mode)
        for row in dl.rules(board, peers, ref, kind, nets):
            if (row.get("supported") and row["source"] == "RP2040_2.4.1"
                    and row["mode"] == "usb_series"
                    and _usb_pair(board, peers, ref, nets, disputed)):
                offer(row.get("nominal"), "RP2040 USB termination", True)
    # Distinct feasible values remain possible even when the model proposed
    # just one. Open sets are never closed by a finite sampling heuristic.
    domain = []
    for q, labels in sorted(support.items()):
        excluded = []
        if hard - {q}:
            excluded.append("distinct specification")
        if connected:
            rules = dl.rules(board, peers, ref, kind, nets, q)
            if not fits(q, window) or any(r.get("conditional") or r["violation"] for r in rules):
                excluded.append("operating condition not cleared")
        proposal = dict(q=q, basis=sorted(labels), exact=q in hard, excluded=excluded)
        if timer:
            proposal["typicalTimerMs"] = dict(insertion=round(4*q/5500, 7),
                                             fault=round(4*q/85000, 7))
        domain.append(proposal)
    survivors = [entry["q"] for entry in domain if entry["exact"] and not entry["excluded"]]
    unique = len(survivors) == 1 and len(hard) == 1
    expected = survivors[0] if unique else None
    # Only now compare both representations against the independent proof.
    a, b = (rated(actual[k], kind) for k in ("sch","pcb"))
    comparable = bool(a and b and a[0] == b[0] and a[1] == b[1])
    conflict = bool(unique and comparable and a[0] != Fraction(str(expected)))
    reason = ("incompatible specifications" if len(hard)>1 else
              "operating evidence disagrees" if hard and not unique else
              "no exact specification" if not unique else
              "nominal mismatch" if conflict else "nominal determined")
    evidence = sorted({s for row in domain for s in row["basis"]})
    if timer:
        evidence.append("LM5069 dedicated TIMER")
    return dict(unique=unique, q=expected, conflict=conflict, reason=reason,
                comparable=comparable, evidence=evidence, alternatives=domain,
                specified=bool(hard), unit="ohm" if kind=="R" else "pF",
                inserted=missing, pinCheck=connected)


@lru_cache(maxsize=2)
def _parse(sch, brd):
    facts, parts, doc = analyze(dict(sch=sch, brd=brd))
    return facts, parts, doc, dl.disputed(doc), *_index(doc, facts["devices"])


def infer_all(data, wide=None, trials=()):
    """One parse, one component / chip index, same rules as individual proofs."""
    ctx = _parse(data["sch"], data["brd"])
    frozen = tuple(trials or ())
    return {ref:_proof(ctx, ref, wide, frozen) for ref in sorted(ctx[1])}


def infer(data, ref, wide=None, trials=()):
    """q is an exact nominal in ohms or pF. Conflict needs two matching observed values."""
    try:
        context = _parse(data["sch"], data["brd"])
    except (LookupError, TypeError, ValueError, ArithmeticError, AttributeError, StopIteration, ParseError):
        return dict(unique=False, q=None, conflict=False, comparable=False,
                    reason="unsupported circuit input", evidence=[], alternatives=[])
    return _proof(context, ref, wide, tuple(trials or ()))


def _proof(context, ref, wide, trials):
    try:
        return _decision(*context, ref, wide, trials)
    except (LookupError, TypeError, ValueError, ArithmeticError, AttributeError, StopIteration, ParseError) as exc:
        reason = "unresolved identity, connectivity or evidence"
        if str(exc) in {"ordering code and package disagree", "conflicting part identities",
                        "broken target connectivity", "unbound library or population variant"}:
            reason = str(exc)
        return dict(unique=False, q=None, conflict=False, comparable=False,
                    reason=reason, evidence=[], alternatives=[])
