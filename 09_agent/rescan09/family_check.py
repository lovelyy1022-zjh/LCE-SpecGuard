"""Supplementary pre-score ancestry review. Reads frozen source metadata only."""
from importlib.util import module_from_spec, spec_from_file_location
from itertools import combinations
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
spec = spec_from_file_location("rescan_lineage", HERE / "fresh_rescan.py")
fresh = module_from_spec(spec)
spec.loader.exec_module(fresh)


def tokens(repo):
    return re.findall(r"[a-z0-9]+", repo.rsplit("/", 1)[-1].casefold())


def devices(parts):
    # Require two digits inside an alphanumeric product code, not a voltage label.
    return {t for t in parts if re.fullmatch(r"[a-z]+[0-9]{2,}[a-z0-9]*", t)}


def numbers(row):
    return {k: row["structure"][k] for k in
            ("connectedRefs", "rcRefs", "icRefs", "signals", "eligible")}


def compare(current, other, same_batch):
    rows = [current, other]
    a, b = (tokens(row["repo"]) for row in rows)
    common = sorted(devices(a) & devices(b))
    prefix = []
    for x, y in zip(a, b):
        if x != y:
            break
        prefix.append(x)
    if common:
        kind = "sameDeviceToken"
    elif len(prefix) >= 3:
        kind = "sameThreeTokenPrefix"
    elif min(len(a), len(b)) >= 3 and a[0] == b[0] and a[-1] == b[-1] == "block":
        kind = "sharedPlatformBlock"
    else:
        return None
    out = dict(ids=[r["id"] for r in rows] if same_batch else [current["id"]],
               kind=kind, deviceTokens=common, prefix=prefix,
               repos=[r["repo"] for r in rows], sameBatch=same_batch)
    if "structure" in other:
        out.update(counts=[numbers(r) for r in rows],
                   sameCounts=numbers(current) == numbers(other),
                   sameCommit=current["commit"] == other["commit"],
                   sameFiles={k: current["files"][k]["sha256"] == other["files"][k]["sha256"]
                              for k in fresh.KINDS})
    return out


def review():
    rows = fresh.projects()
    data = json.loads(fresh.MANIFEST.read_bytes())
    used = fresh.history(data["history"]["inventory"])
    previous = {r["repo"].casefold(): r for r in fresh.roles.projects()}
    prior = [previous.get(name, dict(repo=name)) for name in sorted(used["repositories"])]
    pairs = [(row, earlier, False) for row in rows for earlier in prior]
    pairs.extend((a, b, True) for a, b in combinations(rows, 2))
    flagged = [found for pair in pairs if (found := compare(*pair))]
    related = {i for item in flagged if item["kind"] != "sharedPlatformBlock" for i in item["ids"]}
    broad = {i for item in flagged for i in item["ids"]}
    return dict(protocol="source-only sensitivity analysis, separate from original sample",
                manifest=fresh.PIN, historicalRepositories=len(prior), comparisons=len(pairs),
                omit=sorted(related), omitIncludingPlatform=sorted(broad), pairs=flagged)


if __name__ == "__main__":
    result = review()
    frozen = json.loads((HERE / "family_check.json").read_bytes())
    if result != frozen:
        raise ValueError("source similarity evidence changed")
    print("metadata checked", result["comparisons"], "sensitivity exclusions", result["omit"])
