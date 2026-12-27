"""Verify the public branchwise09 cohort and historical exclusions, offline by default."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "48607f0f1f475e2b85f52f9fb3dd90816d25f18c8a50035402f8d74c46369e0d"
spec = spec_from_file_location("branch_previous", HERE.parent / "intentpair09" / "fresh_pair.py")
last = module_from_spec(spec)
spec.loader.exec_module(last)
a, prev, check, digest, KINDS = last.a, last.prev, last.check, last.digest, last.KINDS
clue, aliases, raw_file = last.clue, last.aliases, last.raw_file
LICENSES = last.LICENSES
classes = last.classes
RANK = ("templateFree", "freeThrough", "evidenceGroups", "passiveMPN", "through",
        "mpnRefs", "chipModels", "strictPeer", "noClass", "noPeer")


def history(inventory):
    prior = json.loads(last.MANIFEST.read_bytes())
    check(prev.canonical(prior) == last.PIN, "prior manifest drift")
    used = last.history(prior["history"]["inventory"])
    pool = prior["selection"]["candidates"]
    check(set(inventory) == {r["repo"].casefold() for r in pool}, "archive coverage")
    for item in pool:
        repo = item["repo"].casefold()
        used["repositories"].add(repo)
        if item["commit"]:
            used["revisions"].add(item["commit"])
        used["aliases"].update(aliases(repo))
        a.old.remember(used, item["repo"])
        for path, checksum in inventory[repo].items():
            used["files"].add(checksum)
            a.old.remember(used, path[:-4])
            used["aliases"].update(aliases(path[:-4]))
    return used


def license_id(repo, readme, notice):
    """Check a pinned repository notice or an explicit statement about the design."""
    intro = " ".join(readme.decode("utf8", "replace").lower().split())
    check(not re.search(r"non[- ]?commercial|creativecommons\.org/licenses/[^ /]*nc|"
                        r"(?:hardware|design files).{0,80}(?:proprietary|all rights reserved)",
                        intro), "hardware restrictions")
    try:
        return last.license_id(repo, readme, notice)
    except ValueError:
        if re.search(r"(?:hardware|boards?|design files|schematics?|pcb).{0,65}"
                     r"(?:mit licen[sc]e|licensed (?:under )?mit\b)", intro):
            return "MIT"
        if re.search(r"cern ohl[\s.v-]*1\.2\b", intro):
            return "CERN-OHL-1.2"
        raise


def historical_owners(used):
    return {r.split("/", 1)[0].casefold() for r in used["repositories"]}


def manufacturer_info(doc):
    """Count explicit manufacturer numbers on populated references only.

    This is source selection metadata. Do not pass the original document or these
    per-reference values to a solver. Attribute names alone are not evidence.
    """
    from collections import defaultdict
    identifiers = {"MPN", "MANUFACTURERPARTNUMBER", "MANUFACTURERPARTNO",
                   "MFRPN", "MFRPARTNUMBER", "MFRPARTNO", "MFGPARTNUMBER", "MFGPN"}
    parts = {p.get("name"): p for p in doc["sch"].findall(".//parts/part")}
    elements = {p.get("name"): p for p in doc["brd"].findall(".//elements/element")}
    lookup = defaultdict(list)
    for lib in doc["sch"].findall(".//libraries/library"):
        for ds in lib.findall("devicesets/deviceset"):
            for dev in ds.findall("devices/device"):
                lookup[(lib.get("name"), ds.get("name"), dev.get("name", ""))].append((lib.get("urn"), dev))
    numbers = {}
    for ref in sorted(parts.keys() & elements.keys()):
        part, element = parts[ref], elements[ref]
        sources = [part, element]
        key = part.get("library"), part.get("deviceset"), part.get("device", "")
        uid = part.get("library_urn")
        devices = [dev for urn, dev in lookup[key] if not uid or urn == uid]
        if len(devices) == 1:
            sources.extend(t for t in devices[0].findall("technologies/technology")
                           if t.get("name", "") == part.get("technology", ""))
        vals = set()
        for node in sources:
            for attr in node.findall("attribute"):
                if re.sub(r"[^A-Z0-9]", "", attr.get("name", "").upper()) not in identifiers:
                    continue
                value = attr.get("value", "").strip().upper()
                if (re.fullmatch(r"[A-Z0-9][A-Z0-9./_+(),#-]{3,79}", value)
                        and re.search(r"[A-Z]", value) and re.search(r"\d", value)
                        and not re.fullmatch(r"(?:C\d{4,}|[RCL]?\d{4}|\d+(?:\.\d+)?[RKMNPU]F?)", value)):
                    vals.add(value)
        if len(vals) == 1:
            numbers[ref] = vals.pop()
    return numbers


def enrich(pair, stats):
    doc = prev.blind._parse(pair)
    numbers = manufacturer_info(doc)
    eligible = set(prev.blind.eligible(pair))
    # A component model printed in VALUE is counted separately, never as an MPN.
    chips = {el.get("name") for el in doc["brd"].findall(".//elements/element")
             if re.fullmatch(r"(?:U|IC)\d+", el.get("name", "").upper()) and
             re.fullmatch(r"[A-Z]{1,10}[- ]?\d{2,}[A-Z0-9./_+-]*", el.get("value", "").strip().upper())}
    return dict(stats, mpnRefs=len(numbers), passiveMPN=len(eligible & numbers.keys()),
                evidenceGroups=int(bool(numbers)) + int(bool(stats["through"])), chipModels=len(chips))


def structure(pair):
    return enrich(pair, last.structure(pair))



def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("branchwise09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = historical_owners(used)
    rows = []
    for row in sorted((c for c in candidates if "reason" not in c), key=order):
        owner = row["repo"].casefold().split("/")[0]
        marks = aliases(row["repo"]) | aliases(row["stem"])
        if owner in owners or marks & used["aliases"]:
            continue
        try:
            prev.exclude(used, row)
        except ValueError:
            continue
        owners.add(owner)
        used["aliases"].update(marks)
        rows.append(row)
        if len(rows) == 12:
            break
    check(len(rows) == 12, "twelve independent repositories required")
    return rows


def projects():
    source = json.loads(MANIFEST.read_bytes())
    check(prev.canonical(source) == PIN, "manifest drift")
    used = history(source["history"]["inventory"])
    exclusion = prev.canonical({k: sorted(v) for k, v in used.items()})
    check(exclusion == source["history"]["exclusionSHA256"], "exclusion drift")
    check(prev.canonical(source["selection"]) == source["selectionSHA256"], "selection drift")
    pool = source["selection"]["candidates"]
    check(len({r["repo"].casefold() for r in pool}) == len(pool), "duplicate repository")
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
        check(row["license"]["id"] in LICENSES, "unexpected license")
        check(set(row["files"]) == set(KINDS), "incomplete design")
        for key in ("readme", "notice", *KINDS):
            ref = row["files"][key] if key in KINDS else row["license"][key]
            url = prev.reference(row["repo"], row["commit"], ref["path"], b"")["url"]
            check(ref["url"] == url and re.fullmatch("[a-f0-9]{64}", ref["sha256"]), "bad link")
            if key in KINDS:
                check(ref["path"] == row["stem"] + "." + key, "wrong EAGLE stem")
    return rows


def verify(row, pair):
    check(set(pair) == set(KINDS) and
          all(digest(pair[k]) == row["files"][k]["sha256"] for k in KINDS), "changed EAGLE file")
    check(structure(pair) == row["structure"], "eligibility drift")


def read_pairs(folder):
    pairs = {}
    for row in projects():
        target = Path(folder) / row["id"]
        pair = {ext: (target / ("board." + ext)).read_bytes() for ext in KINDS}
        verify(row, pair)
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    for row in projects():
        def read(ref):
            blob = raw_file(row["repo"], row["commit"], ref["path"])
            check(digest(blob) == ref["sha256"], "upstream file changed")
            return blob
        lic = row["license"]
        check(license_id(row["repo"], read(lic["readme"]), read(lic["notice"])) == lic["id"],
              "license drift")
        pair = {ext: read(row["files"][ext]) for ext in KINDS}
        verify(row, pair)
        prev.store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))




