"""Independent CAM supplement. Never mix prior screening copies into the fresh cohort."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "50c10b3ede607d0727bd91bad5e099493ea056d21f293987635c4989ce968065"
spec = spec_from_file_location("staged_sources", HERE.parent / "staged09/sources/fresh_staged.py")
main = module_from_spec(spec)
spec.loader.exec_module(main)
check, digest, extra = main.check, main.digest, main.extra
read_assembly = main.read_assembly
read_placements = main.read_placements
read_placement = main.read_placement


def projects(group="fresh"):
    check(group in ("fresh", "course", "development"), "unknown validation group")
    data = extra.checked(MANIFEST, PIN)
    check(data["fresh"] == data["course"] == [], "only two development fixtures allowed")
    if group != "development":
        return []
    screened = extra.checked(main.MANIFEST, main.PIN)["screened"]
    used = main.history()
    check(extra.stamp(used) == data["history"][group], "historical exclusions changed")
    known = main.layouts()
    owners = main.base.historical_owners(used)
    owners.update(r["repo"].split("/")[0].casefold() for r in main.projects())
    rows = data[group]
    check(len(rows) == 2,
          "wrong cohort count")
    for i, row in enumerate(rows, 1):
        code = "d"
        check(row["id"] == f"{code}{i:02}" and row["group"] == group, "invalid ID")
        repo = row["repo"].casefold()
        check(repo in screened, "outside prior screening")
        source = screened[repo]
        check(row["commit"] == source["commit"] and all(
              source["files"][v["path"]] == v["sha256"] for v in row["files"].values()),
              "archive mismatch")
        check(0 < row["structure"]["readable"] <= row["structure"]["strict"] <=
              row["structure"]["eligible"], "missing strict case")
        main.verify_links(row)
        main.exclude(row, used, owners, known)
    return rows


def read_pairs(folder, group="fresh"):
    rows = projects(group)
    pairs = {}
    for row in rows:
        pair = {k: main.read_checked(folder, row, "board."+k, row["files"][k])
                for k in main.KINDS}
        check(main.base.patterns(pair["brd"]) == row["patterns"], "layout drift")
        pairs[row["id"]] = pair
    return pairs


def exclusions():
    data = extra.checked(MANIFEST, PIN)
    archive = data["screened"]
    used = extra.extend(main.exclusions(),
                        [dict(repo=k, commit=x["commit"]) for k, x in archive.items()],
                        {k: x["files"] for k, x in archive.items()})
    for row in data["fresh"] + data["development"]:
        used["files"].update(item["sha256"] for _, item in main.entries(row))
    return used


def layouts():
    past = main.layouts()
    for group in ("fresh", "development"):
        for row in projects(group):
            past[row["files"]["brd"]["sha256"]] = row["patterns"]
    return past


if __name__ == "__main__":
    import argparse

    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    args = cli.parse_args()
    for name in ("fresh", "development"):
        for row in projects(name):
            read_assembly(args.folder, row)
            read_placements(args.folder, row)
        print(name, len(read_pairs(args.folder, name)))
