"""Frozen EAGLE + same-revision CAM assembly and placement sources for staged09."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path, PurePosixPath
import re

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "6ec6b7145305cbd94b6f12407466539ccba52cf52776162631b19ad3403e0666"
PRIOR = HERE.parents[1] / "nominal09"
spec = spec_from_file_location("staged_prior", PRIOR / "fresh_nominal.py")
base = module_from_spec(spec)
spec.loader.exec_module(base)
check, digest, extra = base.check, base.digest, base.extra
KINDS = ("sch", "brd")
SIDES = ("front", "back")


def procure():
    return extra.checked(PRIOR / "procure" / "sources.json", "5ec63738de73b6b4938d4f7fe06399e0c876ef2b663baa1b82dd6120fd001c07")


def history():
    prior = base.exclusions()
    more = procure()
    archive = {info["path"]: info["sha256"] for r in more["boards"].values()
               for key, info in r["files"].items() if key in KINDS}
    extra.extend(prior, [dict(repo=more["repo"], commit=more["revision"])],
                 {more["repo"].casefold(): archive})
    prior["files"].update(info["sha256"] for r in more["boards"].values()
                          for info in r["files"].values())
    prior["files"].update(info["sha256"] for info in more["other"].values())
    for r in extra.checked(base.MANIFEST, base.PIN)["projects"]:
        if r.get("assembly"):
            prior["files"].add(r["assembly"]["sha256"])
    return prior


def past_layouts():
    past = base.layouts()
    for row in extra.checked(base.MANIFEST, base.PIN)["projects"] + list(procure()["boards"].values()):
        key = row["files"]["brd"]["sha256"]
        check(key not in past, "prior board reused")
        past[key] = row["patterns"]
    return past


def entries(row):
    for k in KINDS:
        yield "board." + k, row["files"][k]
    yield "assembly.txt", row["assembly"]
    for side in SIDES:
        if side in row["placement"]:
            yield side + ".txt", row["placement"][side]


def verify_links(row):
    repo, commit = row["repo"], row["commit"]
    check(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and
          re.fullmatch(r"[a-f0-9]{40}", commit), "invalid repository pin")
    check(set(row["files"]) == set(KINDS), "missing drawing")
    stem = row["stem"]
    for k in KINDS:
        check(row["files"][k]["path"] == stem + "." + k, "incorrect EAGLE pairing")
    assembly = PurePosixPath(row["assembly"]["path"])
    name = PurePosixPath(stem).name
    check(assembly.parts[-3:] == ("CAMOutputs", "Assembly", name + ".txt"),
          "unrelated CAM assembly")
    check(set(row["placement"]) and set(row["placement"]) <= set(SIDES), "missing placement")
    for side, item in row["placement"].items():
        path = PurePosixPath(item["path"])
        check(path.parent == assembly.parent and path.stem == f"PnP_{name}_{side}"
              and path.suffix in (".txt", ".csv"), "unrelated placement file")
    for _, item in entries(row):
        path = item["path"]
        check(all(p not in ("", ".", "..") for p in path.split("/")) and "\\" not in path,
              "invalid path")
        check(re.fullmatch("[a-f0-9]{64}", item["sha256"]) and
              item["url"] == base.prev.reference(repo, commit, path, b"")["url"],
              "invalid pinned source")


def exclude(row, used, owners, known):
    owner = row["repo"].split("/", 1)[0].casefold()
    marks = base.aliases(row["repo"]) | base.aliases(row["stem"])
    check(owner not in owners and not marks & used["aliases"], "owner or family overlap")
    check(not any(h[k] == row["patterns"][k] for h in known.values()
                  for k in ("layout", "wiring")), "duplicate layout or net topology")
    check(not {f["sha256"] for _, f in entries(row)} & used["files"], "repeated source")
    base.prev.exclude(used, row)
    used["aliases"].update(marks)
    used["files"].update(f["sha256"] for _, f in entries(row))
    owners.add(owner)
    known[row["files"]["brd"]["sha256"]] = row["patterns"]


def projects():
    data = extra.checked(MANIFEST, PIN)
    used = history()
    known = past_layouts()
    check(extra.stamp(used) == data["history"]["excluded"] and
          extra.canonical(known) == data["history"]["layouts"], "historical exclusions changed")
    owners = base.historical_owners(used)
    rows = data["projects"]
    check(len(rows) == 12, "expected twelve projects")
    for i, row in enumerate(rows, 1):
        check(row["id"] == f"p{i:02}" and row["structure"]["eligible"] >= 4, "invalid sample")
        verify_links(row)
        archive = data["screened"][row["repo"].casefold()]
        check(archive["commit"] == row["commit"] and
              all(archive["files"][f["path"]] == f["sha256"] for f in row["files"].values()),
              "archive does not match selected board")
        exclude(row, used, owners, known)
    return rows


def exclusions():
    data = extra.checked(MANIFEST, PIN)
    archive = data["screened"]
    used = extra.extend(history(), [dict(repo=k, commit=x["commit"]) for k, x in archive.items()],
                        {k: x["files"] for k, x in archive.items()})
    for row in data["projects"]:
        used["files"].update(f["sha256"] for _, f in entries(row))
    return used


def layouts():
    past = past_layouts()
    for row in projects():
        past[row["files"]["brd"]["sha256"]] = row["patterns"]
    return past


def read_checked(folder, row, name, item):
    raw = (Path(folder) / row["id"] / name).read_bytes()
    check(digest(raw) == item["sha256"], "source bytes changed")
    return raw


def read_pairs(folder):
    pairs = {}
    for row in projects():
        pair = {k: read_checked(folder, row, "board." + k, row["files"][k]) for k in KINDS}
        check(base.patterns(pair["brd"]) == row["patterns"], "changed board geometry")
        pairs[row["id"]] = pair
    return pairs


def read_assembly(folder, row):
    return read_checked(folder, row, "assembly.txt", row["assembly"])


def read_placements(folder, row):
    return {side: read_checked(folder, row, side + ".txt", row["placement"][side])
            for side in SIDES if side in row["placement"]}


def read_placement(folder, row):
    """Flatten only for consumers that do not use board side. Prefer read_placements."""
    data = list(read_placements(folder, row).values())
    if len(data) < 2:
        return data[0] if data else None
    return data[0] + (b"" if data[0].endswith(b"\n") else b"\n") + data[1]


def fetch(folder):
    for row in projects():
        dest = Path(folder) / row["id"]
        dest.mkdir(parents=True, exist_ok=True)
        for name, item in entries(row):
            target = dest / name
            if target.exists():
                read_checked(folder, row, name, item)
                continue
            raw = base.raw_file(row["repo"], row["commit"], item["path"])
            check(digest(raw) == item["sha256"], "upstream bytes changed")
            with target.open("xb") as f:
                f.write(raw)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.fetch:
        fetch(args.folder)
    for project in projects():
        read_assembly(args.folder, project)
        read_placements(args.folder, project)
    print("verified EAGLE/CAM projects", len(read_pairs(args.folder)))
