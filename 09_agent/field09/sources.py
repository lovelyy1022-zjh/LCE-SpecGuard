"""Pinned, read-only EAGLE inputs. No private boards, code downloads or API keys."""
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "sources.json"
KINDS = ("sch", "brd")
HISTORY = ("analog09", "spice09", "intent09", "power09", "recover09", "function09",
           "equiv09", "net09", "witness09")


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return sha256(data).hexdigest()


def identity(name):
    tokens = re.findall(r"[a-z0-9]+", name.lower())
    tokens = [t for t in tokens if t not in {"adafruit", "sparkfun", "breakout", "hardware",
                                             "qwiic", "pcb", "pcbs", "board", "boards", "rev"}]
    return "".join(tokens), set(t for t in tokens if re.fullmatch(r"[a-z]+\d{3,}[a-z0-9]*", t))


def exclude(used, repo, stem, rev, hashes):
    """Block the same repository, commit, normalized name, IC family or either file."""
    names, codes = set(), set()
    for name in (repo.split("/")[-1], stem.split("/")[-1]):
        token, parts = identity(name)
        if token:
            names.add(token)
        codes.update(parts)
    candidate = {"repositories": {repo.casefold()}, "revisions": {rev}, "files": set(hashes),
                 "names": names, "families": codes}
    for kind, values in candidate.items():
        check(not used[kind].intersection(values), "overlap: " + kind)
    for kind, values in candidate.items():
        used[kind].update(values)


def history():
    used = {k: set() for k in ("repositories", "revisions", "files", "names", "families")}
    manifests = {}
    for folder in HISTORY:
        for name in (["boards.json", "confirm_boards.json"] if folder in ("recover09", "witness09")
                     else ["boards.json"]):
            p = HERE.parent / folder / name
            content = p.read_bytes().replace(b"\r\n", b"\n")
            manifests[folder + "/" + name] = digest(content)
            for item in json.loads(content):
                used["repositories"].add(item["repo"].casefold())
                for rev in (item, item.get("history")):
                    if not rev:
                        continue
                    used["revisions"].add(rev.get("commit", rev.get("revision")))
                    used["files"].update(rev["files"].values())
                    for value in (item["repo"], rev["stem"]):
                        token, parts = identity(value.split("/")[-1])
                        if token:
                            used["names"].add(token)
                        used["families"].update(parts)
    summary = dict(manifests=manifests, uniqueCounts={k: len(v) for k, v in used.items()},
                   inventorySHA256=digest(json.dumps({k: sorted(v) for k, v in used.items()},
                                                     sort_keys=True).encode()))
    return used, summary


def structural(pair):
    """Count references only. Never inspect net names, values, connectivity roles or faults."""
    for raw in pair.values():
        check(len(raw) <= 8_000_000 and b"<!ENTITY" not in raw.upper(), "unsupported XML")
    sch = ET.fromstring(pair["sch"]).find("drawing/schematic")
    brd = ET.fromstring(pair["brd"]).find("drawing/board")
    check(sch is not None and brd is not None, "not EAGLE XML")
    refs = {el.get("name") for el in brd.findall("elements/element")}
    refs &= {el.get("name") for el in sch.findall("parts/part")}
    refs &= {el.get("element") for el in brd.findall("signals/signal/contactref")}
    refs &= {el.get("part") for el in sch.findall(".//nets/net/segment/pinref")}
    refs.discard(None)
    rc = sum(bool(re.fullmatch("[RC][0-9]+", ref)) for ref in refs)
    ic = sum(bool(re.fullmatch("(U|IC)[0-9]+", ref)) for ref in refs)
    signals = len(brd.findall("signals/signal"))
    check(8 <= len(refs) <= 100 and rc >= 4 and ic >= 1 and signals >= 3, "structural limits")
    return dict(connectedRefs=len(refs), rcRefs=rc, icRefs=ic, signals=signals)


def raw_file(repo, rev, path):
    check(re.fullmatch(r"(adafruit|sparkfun)/[A-Za-z0-9_.-]+", repo)
          and re.fullmatch("[a-f0-9]{40}", rev), "bad source")
    check(all(x not in ("", ".", "..") for x in path.split("/")) and "\\" not in path, "bad path")
    url = f"https://raw.githubusercontent.com/{repo}/{rev}/" + quote(path, safe="/")
    with urlopen(Request(url, headers={"User-Agent": "EAGLE-public-hardware-review"}), timeout=35) as res:
        check(res.url == url, "redirect")
        data = res.read(8_000_001)
    check(len(data) <= 8_000_000, "oversized source")
    return data


def projects():
    manifest = json.loads(SOURCES.read_bytes())
    seen, old = history()
    check(manifest["version"] == 1 and manifest["history"] == old, "historical inventory changed")
    rows = manifest["projects"]
    check(4 <= len(rows) <= 10, "project count")
    for i, row in enumerate(rows, 1):
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "unexpected project entry")
        check(row["license"]["id"] in {"CC-BY-SA-3.0", "CC-BY-SA-4.0"}, "license")
        hashes = set()
        for k in KINDS:
            f = row["files"][k]
            check(f["path"] == row["stem"]+"."+k and re.fullmatch("[0-9a-f]{64}", f["sha256"]),
                  "invalid paired design paths")
            hashes.add(f["sha256"])
        check(len(hashes) == 2, "unpaired files")
        exclude(seen, row["repo"], row["stem"], row["commit"], hashes)
    return rows


def read_pairs(folder):
    """Offline by default. Return original bytes keyed by public ID and sch/brd."""
    result = {}
    for row in projects():
        p = Path(folder) / row["id"]
        pair = {k: (p / ("board." + k)).read_bytes() for k in KINDS}
        check(all(digest(raw) == row["files"][k]["sha256"] for k, raw in pair.items()),
              "source bytes changed")
        check(structural(pair) == row["structure"], "structural counts changed")
        result[row["id"]] = pair
    return result


def fetch(folder):
    """Download only pinned project XML and verify upstream notices in memory."""
    for row in projects():
        target = Path(folder) / row["id"]
        files = {}
        for k in ("notice", "readme", *KINDS):
            f = row["files"][k] if k in KINDS else row["license"][k]
            raw = raw_file(row["repo"], row["commit"], f["path"])
            check(digest(raw) == f["sha256"], "upstream digest changed")
            if k in KINDS:
                files[k] = raw
        check(structural(files) == row["structure"], "unexpected board")
        target.mkdir(parents=True, exist_ok=True)
        for k, raw in files.items():
            dest = target / ("board." + k)
            if dest.exists():
                check(dest.read_bytes() == raw, "refusing to change an existing input")
            else:
                with dest.open("xb") as f:
                    f.write(raw)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true", help="fetch pinned public designs from GitHub")
    args = parser.parse_args()
    pairs = (fetch if args.fetch else read_pairs)(args.folder)
    print("verified EAGLE pairs", len(pairs))
