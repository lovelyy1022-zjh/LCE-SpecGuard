"""Pinned fresh public EAGLE inputs. No scoring or fault injection in this module."""
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
FIELD = HERE.parent / "field09"


def local_module(stem):
    spec = spec_from_file_location("field09_" + stem, FIELD / (stem + ".py"))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prior = local_module("sources")
blind = local_module("blind")
check, digest, KINDS = prior.check, prior.digest, prior.KINDS


def canonical(obj):
    return digest(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode())


def family(names):
    """Conservative extra screen for series suffixes, including rev/model qualifiers."""
    return {f for name in names for f in re.findall(r"[a-z]+\d{3}", name.lower())}


def history():
    used, old = prior.history()
    previous = json.loads(prior.SOURCES.read_bytes())
    for row in prior.projects():
        prior.exclude(used, row["repo"], row["stem"], row["commit"],
                      [row["files"][ext]["sha256"] for ext in KINDS])
    check(len(used["repositories"]) == 90, "unexpected number of historical repositories")
    summary = dict(manifests={**old["manifests"], "field09/sources.json":
                              digest(prior.SOURCES.read_bytes().replace(b"\r\n", b"\n"))},
                   uniqueCounts={key: len(s) for key, s in used.items()})
    # The previous shortlist also included projects outside the scored 90.
    extras = set(r.casefold() for r in previous["selection"]["candidates"]) - used["repositories"]
    summary["additionalReposExcluded"] = sorted(extras)
    for repo in extras:
        used["repositories"].add(repo)
        name, tokens = prior.identity(repo.split("/")[-1])
        used["names"].add(name)
        used["families"].update(tokens)
    used["series"] = family(used["families"])
    summary["exclusionSHA256"] = canonical({k: sorted(s) for k, s in used.items()})
    return used, summary


def exclude(used, row):
    families = family([row["repo"].split("/")[-1], row["stem"].split("/")[-1]])
    check(not used["series"].intersection(families), "overlap: model series")
    prior.exclude(used, row["repo"], row["stem"], row["commit"],
                  [row["files"][ext]["sha256"] for ext in KINDS])
    used["series"].update(families)


def structural(pair):
    # Only aggregate counts leave the eligibility checker.
    stats = prior.structural(pair)
    check(stats["connectedRefs"] <= 50 and stats["rcRefs"] >= 5, "structural limits")
    stats["eligible"] = len(blind.eligible(pair))
    check(stats["eligible"] >= 3, "too few eligible references")
    return stats


def reference(repo, commit, name, raw):
    return dict(path=name, sha256=digest(raw),
                url=f"https://github.com/{repo}/blob/{commit}/" + quote(name, safe="/"))


def store(folder, row, pair):
    target = Path(folder) / row["id"]
    target.mkdir(parents=True, exist_ok=True)
    for ext, raw in pair.items():
        path = target / ("board." + ext)
        if path.exists():
            check(path.read_bytes() == raw, "refusing to overwrite a different input")
        else:
            with path.open("xb") as f:
                f.write(raw)


PLAN = "bee7213069fdd030a39b6fadd5b066d1ed59197f885779abd2c318607cf1505d"

def projects():
    source = json.loads(MANIFEST.read_bytes())
    used, summary = history()
    check(source["version"] == 1 and source["history"] == summary, "historical inventory drift")
    check(source["selectionSHA256"] == canonical(source["selection"]) == PLAN, "changed selection")
    rows = source["projects"]
    check(len(rows) == 8, "expected exactly eight boards")
    rejected = {entry["repo"] for entry in source["rejected"]}
    order = [p for p in source["selection"]["candidates"] if p["repo"] not in rejected]
    check(len(order) >= 8, "incomplete candidate set")
    for i, (row, expected) in enumerate(zip(rows, order[:8], strict=True), 1):
        check(all(row[k] == expected[k] for k in ("repo", "commit", "stem")), "wrong candidate order")
        check(row["id"] == f"p{i:02}" and row["public"] is True and row["fork"] is False,
              "invalid public project ID")
        license_id = "CC-BY-SA-3.0" if row["repo"].startswith("adafruit/") else "CC-BY-SA-4.0"
        check(row["license"]["id"] == license_id, "unexpected license")
        for key in ("readme", "notice"):
            ref = row["license"][key]
            path = ref["path"]
            check(ref["url"] == f'https://github.com/{row["repo"]}/blob/{row["commit"]}/' +
                  quote(path, safe="/") and re.fullmatch("[a-f0-9]{64}", ref["sha256"]),
                  "invalid attribution link")
        check(set(row["files"]) == set(KINDS), "missing design file")
        for ext, f in row["files"].items():
            check(f["path"] == row["stem"] + "." + ext and re.fullmatch("[a-f0-9]{64}", f["sha256"]),
                  "unexpected source path")
        check(row["files"]["brd"]["sha256"] != row["files"]["sch"]["sha256"], "identical files")
        exclude(used, row)
    return rows


def read_pairs(folder):
    """Read local copies only after validating membership, order, hashes and eligibility."""
    pairs = {}
    for row in projects():
        board = Path(folder) / row["id"]
        pair = {ext: (board / ("board." + ext)).read_bytes() for ext in KINDS}
        check(all(digest(raw) == row["files"][k]["sha256"] for k, raw in pair.items()),
              "changed EAGLE file")
        check(structural(pair) == row["structure"], "eligibility drift")
        pairs[row["id"]] = pair
    return pairs


def fetch(folder):
    """Fetch pinned public XML and verify upstream licensing notices in memory."""
    for row in projects():
        pair = {}
        for k in ("notice", "readme", *KINDS):
            f = row["files"][k] if k in KINDS else row["license"][k]
            data = prior.raw_file(row["repo"], row["commit"], f["path"])
            check(digest(data) == f["sha256"], "upstream file changed")
            if k in KINDS:
                pair[k] = data
        check(structural(pair) == row["structure"], "changed counts")
        store(folder, row, pair)
    return read_pairs(folder)


if __name__ == "__main__":
    from argparse import ArgumentParser
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true", help="retrieve the listed public files")
    args = parser.parse_args()
    print("verified EAGLE pairs", len((fetch if args.fetch else read_pairs)(args.folder)))
