"""Verify the public intentpair09 cohort and historical exclusions, offline by default."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "ab7cf6433d9edc53c048c93a8b806178d667c08596ae374e63d93826b09da4c1"
spec = spec_from_file_location("pair_previous", HERE.parent / "loop09" / "fresh_loop.py")
last = module_from_spec(spec)
spec.loader.exec_module(last)
a, prev, check, digest, KINDS = last.a, last.prev, last.check, last.digest, last.KINDS
clue, aliases, raw_file = last.clue, last.aliases, last.raw_file
RANK = ("templateFree", "freeThrough", "through", "strictPeer", "noClass", "noPeer")
LICENSES = last.LICENSES | {"CC-BY-SA-2.5", "CC-BY-SA-2.0", "CC-BY-3.0", "CC-BY-2.5", "CC-BY-2.0",
                            "CERN-OHL-1.2", "CERN-OHL-S-2.0", "CERN-OHL-P-2.0", "CERN-OHL-W-2.0"}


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
    """Also accept a project README with an explicit hardware or design license."""
    intro = " ".join(readme.decode("utf8", "replace").lower().split())
    text = " ".join(notice.decode("utf8", "replace").lower().split())
    check(not re.search(r"\bnon[- ]?commercial\b|(?:hardware|design files).{0,80}(?:proprietary|all rights reserved)",
                        intro), "hardware restrictions")
    if notice != readme or repo.startswith(("sparkfun/", "adafruit/")):
        try:
            return last.license_id(repo, readme, notice)
        except ValueError:
            pass
    text = text if notice == readme else text + " " + intro
    if re.search(r"(?:hardware|design|pcb|schematic|project|circuit|board|works?|files?)", text):
        matches = re.findall(r"creativecommons\.org/licenses/(by(?:-sa)?)/([234]\.[05])(?:/|\b)", text)
        if len(set(matches)) == 1:
            kind, rev = matches[0]
            result = f"CC-{kind.upper()}-{rev}"
            if result in LICENSES:
                return result
        cc = re.findall(r"\bcc[- ]+by[- ]+sa[- ]+([234]\.[05])\b", text)
        if len(set(cc)) == 1 and "CC-BY-SA-" + cc[0] in LICENSES:
            return "CC-BY-SA-" + cc[0]
    if "cern open hardware licen" in text or "cern-ohl" in text:
        if re.search(r"cern(?: open hardware licen[sc]e|-ohl)[, v.-]*1\.2\b", text):
            return "CERN-OHL-1.2"
        match = re.search(r"cern-ohl-([spw])[- ]2\.0", text)
        if match:
            return f"CERN-OHL-{match[1].upper()}-2.0"
    raise ValueError("license not confirmed")


def classes(doc):
    """Match a unique board package and two plated pads, never infer from its name."""
    labels = last.classes(doc)
    board = doc["brd"]
    elems = {item.get("name"): item for item in board.findall(".//elements/element")}
    libraries = board.findall(".//libraries/library")
    for ref, flags in labels.items():
        part = elems[ref]
        urn = part.get("library_urn")
        packages = [p for lib in libraries if lib.get("name") == part.get("library")
                    and (not urn or lib.get("urn") == urn)
                    for p in lib.findall("packages/package") if p.get("name") == part.get("package")]
        pads = packages[0].findall("pad") if len(packages) == 1 else []
        flags["through"] = (len(pads) == 2 and not packages[0].findall("smd")
                            and all(float(p.get("drill", "0")) > 0 for p in pads))
        flags["freeThrough"] = flags["through"] and flags["templateFree"]
    return labels


def structure(pair):
    stats = last.structure(pair)
    labels = classes(prev.blind._parse(pair))
    eligible = prev.blind.eligible(pair)
    for key in ("through", "freeThrough"):
        stats[key] = sum(labels[r][key] for r in eligible)
    return stats



def order(row):
    return tuple(-min(row[k], 4) for k in RANK) + (
        digest(("intentpair09-v1/" + row["repo"]).encode()),)


def select(used, candidates):
    owners = set()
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


