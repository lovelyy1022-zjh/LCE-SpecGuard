"""Advisory residual review. No independent decision to edit or approve a pair."""
from collections import defaultdict
from math import isfinite
import re

from inspector import inspect, nominal, electrical_data, parse_pair, features, quantity, rail


def _named(group, names):
    """An unambiguous pin role, not a signal name guessed from a net suffix."""
    matches = [net for pin, net in group.items()
               if set(pin.upper().split("/")) & names]
    return matches[0] if len(matches) == 1 else None


def evidence(info):
    """Return auditable, JSON-safe observations on a parsed, structurally accepted copy."""
    by_net = defaultdict(set)
    vals = {}
    for r, x in info.items():
        for n in x["nodes"]:
            by_net[n].add(r)
        v = quantity(x["value"])
        if (x["kind"] in ("R", "C") and len(x["nodes"]) == len(set(x["nodes"])) == 2
                and v and isfinite(v) and 1e-15 <= v <= 1e10 and x["pkg"]):
            vals[r] = v
    observations = {}

    def note(rule, refs, proof, **measurements):
        refs = sorted(set(refs))
        if all(nominal(info[r]["kind"], info[r]["device"]) for r in refs):
            return
        observations[rule, tuple(refs)] = dict(
            rule=rule, refs=refs, support=sorted(set(proof)), valuesSI={r: vals[r] for r in refs},
            **measurements)

    def branches(n, kind):
        return [(r, next(m for m in info[r]["nodes"] if m != n)) for r in sorted(by_net[n])
                if r in vals and info[r]["kind"] == kind]

    def match(a, b, kind, test):
        sides = [[(r, m) for r, m in branches(n, kind) if test(m)] for n in (a, b)]
        if any(len(side) != 1 for side in sides):
            return
        (r, p), (s, q) = [side[0] for side in sides]
        if r != s and info[r]["pkg"] == info[s]["pkg"] and info[r]["device"] == info[s]["device"]:
            return r, s, p, q

    def ratio(r, s):
        return max(vals[r], vals[s]) / min(vals[r], vals[s])

    def ground(n):
        return rail(n) == 0

    def bus(a, b, proof):
        pair = match(a, b, "R", rail)
        if not pair:
            return
        r, s, p, q = pair
        if p != q or ratio(r, s) < 10:
            return
        # 30% to 70% of a first-order step with a hypothetical 50 pF bus.
        slow = .8473 * max(vals[r], vals[s]) * 50e-12
        if slow > 5e-6:
            note("paired bus pull-ups", [r, s], proof, rail=p, nets=[a, b],
                 ratio=ratio(r, s), slowRiseUsAt50pF=slow*1e6)

    def bridges(n):
        result = []
        for r in sorted(by_net[n]):
            for g in info[r].get("groups", ()):
                if (g.get("S") == n and g.get("D") and g.get("G")
                        and rail(g["G"]) and rail(g["D"]) is None and g["D"] != n):
                    result.append((r, g["D"], g["G"]))
        return result

    repeated = defaultdict(list)

    def local_outputs(u, x, g):
        # Internal reference / regulator bypass pins must be isolated except
        # for a single shunt cap. Compare copies of the same powered IC only.
        supply = _named(g, {"VIN", "VDD", "VCC"})
        returns = {n for p, n in g.items() if p in ("GND", "VSS") and ground(n)}
        if (not supply or not rail(supply) or len(returns) != 1
                or not x["device"] or not x["pkg"] or not x["value"]):
            return
        for p, n in g.items():
            if (p.upper() not in {"REGOUT", "VREG", "VCAP", "CPOUT", "VREF"}
                    or rail(n) is not None or len(by_net[n]) != 2 or u not in by_net[n]):
                continue
            caps = branches(n, "C")
            if len(caps) == 1 and caps[0][1] in returns:
                r, ret = caps[0]
                signature = (x["device"], x["pkg"], x["value"], p, supply, ret,
                             info[r]["device"], info[r]["pkg"])
                repeated[signature].append((r, u, n))

    def indicator(r, x):
        if (len(x["nodes"]) != 2 or len(x.get("groups", ())) != 1
                or not re.fullmatch(r"LED(?:[-_].*)?", x["device"].upper())):
            return
        g = x["groups"][0]
        anode, cathode = g.get("A"), g.get("C", g.get("K"))
        if not anode or not cathode or anode == cathode:
            return
        mid = anode if ground(cathode) else cathode
        if rail(mid) is not None or len(by_net[mid]) != 2:
            return
        leads = branches(mid, "R")
        if len(leads) != 1:
            return
        part, end = leads[0]
        if mid == cathode and not ground(end):
            return
        supply = anode if mid == cathode else end
        # VCC and VIN are assumptions in the simulator, never nominal voltages here.
        if not re.fullmatch(r"[+]?\d(?:V\d|(?:\.\d+)?V)", supply) or not rail(supply):
            return
        limit = rail(supply) / vals[part]  # Upper bound at zero forward voltage.
        if limit < 20e-6:
            note("indicator current ceiling", [part], [r], rail=supply, upperMicroamps=limit*1e6)

    for u, x in sorted(info.items()):
        indicator(u, x)
        if not re.fullmatch(r"(?:IC|U|X)\$?\d+", u, re.I) or len(set(x["nodes"])) < 4:
            continue
        if re.search("HEADER|CONN|SOCKET|SHIELD|JUMPER", x["device"].upper()):
            continue
        for g in x.get("groups", ()):
            local_outputs(u, x, g)
            for role, left, right in (
                    ("bus", {"SDA", "SMDAT"}, {"SCL", "SMCLK"}),
                    ("crystal", {"XIN", "XI", "XTAL1", "OSC_IN", "XIN32", "XIN32K"}, {"XOUT", "XO", "XTAL2", "OSC_OUT", "XOUT32", "XOUT32K"}),
                    ("differential", {"IN+", "AIN+", "VIN+"}, {"IN-", "AIN-", "VIN-"})):
                a, b = _named(g, left), _named(g, right)
                if (not a or not b or a == b or rail(a) is not None or rail(b) is not None
                        or not {a, b} <= set(x["nodes"])):
                    continue
                if role == "bus":
                    bus(a, b, [u])
                    aa, bb = bridges(a), bridges(b)
                    if len(aa) == len(bb) == 1:
                        (q1, na, ga), (q2, nb, gb) = aa[0], bb[0]
                        if (ga == gb and len({a, b, na, nb}) == 4
                                and info[q1]["device"] == info[q2]["device"]
                                and info[q1]["value"] == info[q2]["value"]):
                            bus(na, nb, [u, q1, q2])
                    continue
                caps = match(a, b, "C", ground)
                if not caps or caps[2] != caps[3]:
                    continue
                c, d = caps[:2]
                if role == "crystal":
                    resonators = [r for r in by_net[a] & by_net[b] if r != u and
                                  re.search("CRYSTAL|XTAL", info[r]["device"].upper())]
                    if len(resonators) == 1 and ratio(c, d) >= 4:
                        note("crystal load pair", [c, d], [u, *resonators], ratio=ratio(c, d))
                else:
                    rs = match(a, b, "R", lambda n: rail(n) is None and n not in (a, b))
                    cross = [r for r, m in branches(a, "C") if m == b]
                    if not rs or rs[2] == rs[3] or len(cross) != 1:
                        continue
                    r, s = rs[:2]
                    tau = [vals[r]*vals[c], vals[s]*vals[d]]
                    if max(tau) >= 10 * min(tau):
                        note("differential RC pair", [r, s, c, d], [u, *cross],
                             legs=[[r, c], [s, d]], timeConstantsS=tau)
    for signature, copies in repeated.items():
        if len(copies) < 2 or len({u for _, u, _ in copies}) != len(copies):
            continue
        a, b = min(copies, key=lambda z: vals[z[0]]), max(copies, key=lambda z: vals[z[0]])
        if ratio(a[0], b[0]) >= 32:
            note("repeated IC bypass", [a[0], b[0]], [a[1], b[1]], pin=signature[3],
                 nets=[a[2], b[2]], ratio=ratio(a[0], b[0]))
    return [observations[k] for k in sorted(observations)]


def review(damaged, saved, *, baseline=None):
    """Use only the same pair's inspector/screen result if supplied. Advisory only."""
    base = inspect(damaged, saved, ()) if baseline is None else baseline
    rows = [] if base["blocks"] else evidence(features(electrical_data(parse_pair(saved))))
    flags = {row["rule"] + ":" + ",".join(row["refs"]) for row in rows}
    return dict(blocks=list(base["blocks"]), concerns=sorted(set(base["concerns"]) | flags),
                evidence=rows)


def review_folders(damaged, saved):
    """Review two already saved project.sch / project.brd pairs without writing."""
    from bench import read_pair
    if damaged.resolve() == saved.resolve():
        raise ValueError("separate damaged and repaired copies required")
    return review(read_pair(damaged), read_pair(saved))


if __name__ == "__main__":
    import argparse
    import json
    from pathlib import Path

    parser = argparse.ArgumentParser(description="Inspect a repair copy without modifying either pair.")
    parser.add_argument("damaged", type=Path)
    parser.add_argument("saved", type=Path)
    args = parser.parse_args()
    print(json.dumps(review_folders(args.damaged, args.saved), ensure_ascii=False, indent=2))
