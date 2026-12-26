"""Lock the arbiter09 public EAGLE sample, source metadata and structural priority."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import json
import re
import sys

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "03beee87f7544274a95360d76e51115897206da207fbd9275247b85078a0045d"
spec = spec_from_file_location("arbiter_previous", HERE.parent / "rescan09" / "fresh_rescan.py")
past = module_from_spec(spec)
spec.loader.exec_module(past)
old, prev, roles = past.old, past.prev, past.roles
check, digest, KINDS = past.check, past.digest, past.KINDS
RANK = ("templateFree", "strictPeer", "noClass", "noPeer")
FLAGS = RANK + ("legacyStrictPeer", "legacyNoClass", "legacyNoPeer", "hiddenValue")


def aliases(name):
    parts = re.findall("[a-z0-9]+", name.split("/")[-1].lower())
    parts = [t for t in parts if t not in {"sparkfun", "adafruit", "pcb", "breakout", "board"}]
    marks = {v for v in parts if re.fullmatch("[a-z]+[0-9]{2,}[a-z0-9]*", v)}
    marks.update({re.match("[a-z]+[0-9]+", v)[0] for v in marks})
    if "rfm" in parts and "lora" in parts:
        marks.add("rfm_lora")
    if len(parts) >= 3:
        marks.add("_".join(parts[:3]))
    return marks


def history(inventory):
    source = json.loads(past.MANIFEST.read_bytes())
    check(prev.canonical(source) == past.PIN, "historical selection drift")
    used = past.history(source["history"]["inventory"])
    for row in past.projects():
        prev.exclude(used, row)
    candidates = source["selection"]["candidates"]
    check(set(inventory) == {r["commit"] for r in candidates}, "historical coverage")
    for row in candidates:
        used["repositories"].add(row["repo"].casefold())
        used["revisions"].add(row["commit"])
        old.remember(used, row["repo"])
        for path, sha in inventory[row["commit"]].items():
            old.remember(used, path[:-4])
            used["files"].add(sha)
    used["aliases"] = set().union(*(aliases(r) for r in used["repositories"]))
    return used

def clue(kind, value):
    """Look for embedded SI labels while ignoring footprints such as 0603/0402."""
    raw = str(value or "").strip().upper().replace("Μ", "U").replace("µ", "U")
    magnitude = r"(?:\d+(?:\.\d+)?|\.\d+)"
    units = (r"(?:OHMS?|Ω|[RKM](?:\d+)?(?:OHMS?|Ω)?)" if kind == "R" else
             r"(?:[PNU]F?|MF|F|[PNU]\d+F?)")
    return bool(re.search(r"(?<![A-Z0-9.])" + magnitude + units + r"(?![A-Z0-9])", raw))


def classes(doc):
    """Use schematic/board library identifiers and attributes, never instance values."""
    spec = spec_from_file_location("arbiter_strata", HERE.parent / "roles09" / "role_inputs.py")
    module = module_from_spec(spec)
    original = sys.path[:]
    try:
        spec.loader.exec_module(module)
        result = module.classes(doc)
        from geo_rebuild import nominal
    finally:
        sys.path[:] = original
    parts = {p.get("name"): p for p in doc["sch"].findall(".//parts/part")}
    board = {p.get("name"): p for p in doc["brd"].findall(".//elements/element")}
    devices = {(lib.get("name"), ds.get("name"), dev.get("name")): dev
               for lib in doc["sch"].findall(".//libraries/library")
               for ds in lib.findall("devicesets/deviceset")
               for dev in ds.findall("devices/device")}
    for ref, entry in result.items():
        p, element = parts[ref], board[ref]
        kind = ref[0]
        names = [p.get(k) for k in ("library", "deviceset", "device", "technology")]
        names.extend(element.get(k) for k in ("library", "package"))
        attrs = [a for xml in (p, element) for a in xml.findall("attribute")]
        dev = devices.get(tuple(names[:3]))
        if dev is not None:
            for tech in dev.findall("technologies/technology"):
                if tech.get("name", "") == p.get("technology", ""):
                    attrs.extend(tech.findall("attribute"))
        names.extend(a.get("value") for a in attrs)
        marked = any(a.get("name", "").upper() in ("VALUE", "RESISTANCE", "CAPACITANCE")
                     and re.fullmatch(r"\d+(?:\.\d+)?", a.get("value", "")) for a in attrs)
        hidden = bool(nominal(kind, p.get("deviceset", "")) or marked or any(clue(kind, v) for v in names))
        for key in ("noPeer", "strictPeer", "noClass"):
            entry["legacy" + key[0].upper() + key[1:]] = entry[key]
            entry[key] = entry[key] and not hidden
        entry["hiddenValue"] = hidden
        entry["templateFree"] = entry["strictPeer"] and entry["noClass"]
    return result


def structure(pair):
    stats = roles.structure(pair)
    return enrich(pair, stats)


def enrich(pair, stats):
    labels = classes(prev.blind._parse(pair))
    eligible = prev.blind.eligible(pair)
    return dict(stats, **{k: sum(labels[r][k] for r in eligible) for k in FLAGS})


def order(entry):
    return tuple(-min(entry[k], 4) for k in RANK) + (digest(("arbiter09-v1/" + entry["repo"]).encode()),)


def select(used, candidates):
    selected = []
    for r in sorted((c for c in candidates if "reason" not in c), key=order):
        marks = aliases(r["repo"]) | aliases(r["stem"])
        if marks.intersection(used["aliases"]):
            continue
        try:
            prev.exclude(used, r)
        except ValueError:
            continue
        used["aliases"].update(marks)
        selected.append(r)
        if len(selected) == 12:
            break
    check(len(selected) == 12, "expected twelve distinct boards")
    return selected

def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(len(pool) == len({r["repo"].casefold() for r in pool}), "duplicate repository")
    check(source["selection"]["checked"] == len(pool), "incomplete screen")
    order_rows = select(used, pool)
    rows = source["projects"]
    for i, (row, item) in enumerate(zip(rows, order_rows, strict=True), 1):
        check(row["repo"] == item["repo"] and row["commit"] == item["commit"]
              and row["stem"] == item["stem"] and row["files"] == item["files"], "wrong selection")
        check(all(item[k] == row["structure"][k] for k in RANK),
              "changed priority")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "unexpected public project ID")
        check(re.fullmatch("[a-f0-9]{40}", row["commit"]), "unpinned commit")
        check(row["license"]["id"] in {"CC-BY-SA-3.0", "CC-BY-SA-4.0"}, "unexpected license")
        check(set(row["files"]) == set(KINDS), "incomplete design")
        for key in ("readme", "notice", *KINDS):
            ref = row["files"][key] if key in KINDS else row["license"][key]
            url = prev.reference(row["repo"], row["commit"], ref["path"], b"")["url"]
            check(ref["url"] == url and re.fullmatch("[a-f0-9]{64}", ref["sha256"]), "bad link")
            if key in KINDS:
                check(ref["path"] == row["stem"] + "." + key, "wrong EAGLE stem")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and all(digest(pair[k]) == row["files"][k]["sha256"]
                                          for k in KINDS), "changed EAGLE file")
    check(structure(pair) == row["structure"], "eligibility drift")


def read_pairs(folder):
    """Verify local copies offline, returning {id: {"sch": bytes, "brd": bytes}}."""
    pairs = {}
    for row in projects():
        board = Path(folder) / row["id"]
        pair = {ext: (board / ("board." + ext)).read_bytes() for ext in KINDS}
        verify(row, pair)
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    """Rebuild the pinned inputs from public GitHub raw files, without overwriting changes."""
    for row in projects():
        def read(ref):
            data = prev.prior.raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(data) == ref["sha256"], "upstream file changed")
            return data

        lic = row["license"]
        check(old.license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license drift")
        pair = {ext: read(row["files"][ext]) for ext in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true", help="retrieve the listed public files")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
