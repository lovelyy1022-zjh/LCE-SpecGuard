"""Additional board loads. Only call with electrical_data(doc) and power.models cards."""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "power09"))
from power import check, connectivity, coupled, digest, features, number, rail

# Digest over the six already hash-checked, normalized model blocks.
CARDS = "7e457032edaac8c4c6302621a2ca60d72da7e2b07017e180634abbcdba827d49"
INTERFACES = (
    ("serial", ("SCL", "SDA")),
    ("serial", ("SCL/SCK", "SDA/SDI/SDO")),
    ("serial", ("SMCLK", "SMDAT")),
    ("SPI", ("SCK", "MOSI", "MISO")),
    ("SPI", ("SCLK", "SDI", "SDO")),
    ("UART", ("RXD", "TXD")),
    ("bridge logic", ("AIN1/PH", "AIN2/EN", "BIN1/PH", "BIN2/EN")),
)


def matched(doc):
    """Exclude components with absent or inconsistent board contact assignments."""
    _, elements, _, wanted, actual, _ = connectivity(doc)
    bad = {k[0] for k in set(wanted) | set(actual)
           if k not in wanted or [net for net, _ in actual.get(k, ())] != [wanted[k]]}
    return set(elements) - bad


def interface(ref, x, rails):
    if len(x["groups"]) != 1 or len(x["nodes"]) < 5:
        return
    identity = (x["device"] + " " + x["pkg"] + " " + x["value"]).upper()
    if not re.fullmatch(r"(?:IC|U|X)\$?\d+", ref.upper()) or not x["pkg"]:
        return
    if re.search(r"CONN|HEADER|SHIELD|SOCKET|MODULE|QWIIC|STEMMA|DNP|DNI|JUMPER|BREAKOUT", identity):
        return
    if ref.upper().startswith("X") and not re.search(r"(?:QFN|LGA|BGA|SOIC|TSSOP|LTR390)", identity):
        return
    pins = x["groups"][0]
    supplies = {n for p, n in pins.items() if p in ("VCC", "VDD", "VS", "VDDD")}
    returns = {n for p, n in pins.items() if re.fullmatch(r"(?:GND|VSS)\d*", p)}
    if len(supplies) != 1 or len(returns) != 1:
        return
    supply, ground = next(iter(supplies)), next(iter(returns))
    if supply not in rails or rail(ground) != 0:
        return
    for family, labels in INTERFACES:
        if all(k in pins for k in labels):
            buses = [pins[k] for k in labels]
            if (len(set(buses)) == len(labels) and all(rail(n) is None for n in buses)
                    and {supply, ground, *buses} <= set(x["nodes"])):
                return family, supply, buses


def expand(info, base, consistent):
    """Preserve the original node set and numbering of power.coupled."""
    names = sorted({n for x in info.values() for n in x["nodes"]})
    ids = {n: f"n{i}" for i, n in enumerate(names)}
    active = {}
    packs = {}
    lines = []
    updated = dict(info)
    for i, (ref, x) in enumerate(info.items()):
        if ref in base["used"] or ref not in consistent:
            continue
        if x["device"] == "RESISTOR_4PACK" and len(x["groups"]) == 4:
            m = re.fullmatch(r"(\d+(?:\.\d+)?[kK]?) +[Pp]ack", x["value"])
            if (m and len(x["nodes"]) == 8 and all(set(g) == {"1", "2"} and
                    g["1"] != g["2"] for g in x["groups"]) and 1 <= number(m[1]) <= 1e7):
                updated[ref] = dict(x, kind="R", value=m[1])
                packs[ref] = "four isolated resistors"
            continue
        item = interface(ref, x, base["rails"])
        if not item:
            continue
        family, supply, buses = item
        node = ids[supply]
        nominal = base["rails"][supply]
        # 1 mA at nominal voltage, switching to 4 mA during the supply test.
        lines.extend([f"Vwx{i} wx{i} 0 pulse(0 1 13u 10n 10n 1u 24u)",
                      f"Bwx{i} {node} 0 I=V({node})*(0.001+0.003*V(wx{i}))/{nominal}"])
        for j, bus in enumerate(buses):
            lines.append(f"Cwx{i}b{j} {ids[bus]} 0 5p")
        active[ref] = dict(model=family + " supply/input proxy", supply=supply, signals=buses)
    return updated, lines, active, packs


def simulate(doc, cards):
    cards = tuple(cards)
    check(digest("\n".join(cards).encode("ascii")) == CARDS, "missing or unexpected model cards")
    info = features(doc)
    base = coupled(info, cards)
    updated, lines, active, packs = expand(info, base, matched(doc))
    # Reuse the single-deck solver including passives, interface drivers and LDO feedback.
    # No exception fallback and no extra coverage before successful transient measurements.
    result = coupled(updated, cards + tuple(lines)) if active or packs else base
    delta = {n: [round((a-b)*1000, 6) for a, b in zip(base["loads"][n], measured)]
             for n, measured in result["loads"].items()}
    check(all(r in result["used"] for r in packs), "resistor pack was not instantiated")
    added = dict(packs)
    for ref, proxy in active.items():
        supply = proxy["supply"]
        check(all(0 < v <= 1.1 * result["rails"][supply] for v in result["loads"][supply])
              and max(map(abs, delta[supply])) > 0.001, "no measured supply response")
        name = proxy["model"]
        added[ref] = name
        result["instances"][name] = result["instances"].get(name, 0) + 1
    result["used"].update(added)
    result.update(added=added, interfaces=active, baseDeck=base["deck"],
                  baseUsed=len(base["used"]), baseWeak=base["weak"],
                  extraDropMv=delta, untested=sorted(set(info) - result["used"].keys()))
    return result
