"""Verify independently sourced EAGLE and original CAM manufacturing files."""
import argparse
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path, PurePosixPath
import re
import subprocess
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "98ba195c3f682cc79b8827a319de6537351c9e754d924ebb2d79540b9cddb2bc"
spec = spec_from_file_location("advance_prior", HERE.parents[1] / "staged_extra09/extra_sources.py")
prior = module_from_spec(spec)
spec.loader.exec_module(prior)
main = prior.main
check, digest, extra = main.check, main.digest, main.extra
KINDS, SIDES = main.KINDS, main.SIDES
read_placements, read_placement = main.read_placements, main.read_placement


def assembly_name(row):
    return "assembly" + PurePosixPath(row["assembly"]["path"]).suffix.lower()


def entries(row):
    for k in KINDS:
        yield "board." + k, row["files"][k]
    yield assembly_name(row), row["assembly"]
    for side in SIDES:
        if side in row["placement"]:
            yield side + ".txt", row["placement"][side]


def verify_links(row):
    repo, pin = row["repo"], row["commit"]
    check(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and
          re.fullmatch(r"[0-9a-f]{40}", pin), "unversioned project")
    check(set(row["files"]) == set(KINDS), "missing drawing")
    for k in KINDS:
        check(row["files"][k]["path"] == row["stem"] + "." + k, "different drawings")
    bill = PurePosixPath(row["assembly"]["path"])
    check(bill.parent.name.casefold() == "assembly" and
          (any(part.lower().startswith("camoutputs") for part in bill.parts[:-1]) or
           (bill.parent.parent.name.casefold() == "manufacturing" and row["placement"])) and
          bill.suffix.lower() in {".txt", ".csv", ".xlsx"}, "missing CAM evidence")
    stem = PurePosixPath(row["stem"]).name
    token = lambda x: re.sub("[^a-z0-9]", "", x.lower())
    check(token(stem) and token(stem) in token(bill.stem), "different design")
    check(set(row["placement"]) <= set(SIDES), "unknown placement side")
    for side, ref in row["placement"].items():
        p = PurePosixPath(ref["path"])
        check(p.parent == bill.parent and "pnp_" in p.name.lower() and
              "_" + side in p.stem.lower() and token(stem) in token(p.stem),
              "placement does not match assembly")
    for _, ref in entries(row):
        path = ref["path"]
        check("\\" not in path and all(x not in ("", ".", "..") for x in path.split("/")),
              "unsafe file name")
        check(main.base.prev.reference(repo, pin, path, b"")["url"] == ref["url"] and
              re.fullmatch("[0-9a-f]{64}", ref["sha256"]), "bad link or digest")


def projects():
    data = extra.checked(MANIFEST, PIN)
    used, known = prior.exclusions(), prior.layouts()
    check(data["history"] == dict(excluded=extra.stamp(used), layouts=extra.canonical(known)),
          "historical screening changed")
    rows = data["projects"]
    owners = main.base.historical_owners(used)
    check(len(rows) == 12, "twelve distinct designs required")
    for i, row in enumerate(rows, 1):
        verify_links(row)
        st = row["structure"]
        check(row["id"] == f"p{i:02}" and 4 <= st["eligible"] <= 120 and
              st["missing"] == st["extra"] == st["mismatch"] == 0 and
              st["matched"] >= 2, "eligibility mismatch")
        screened = data["screened"][row["repo"].casefold()]
        check(screened["commit"] == row["commit"] and all(
              screened["files"][ref["path"]] == ref["sha256"] for ref in row["files"].values()),
              "archive inventory drift")
        main.exclude(row, used, owners, known)
    return rows


def exclusions():
    data = extra.checked(MANIFEST, PIN)
    archive = data["screened"]
    used = extra.extend(prior.exclusions(), [dict(repo=k, commit=r["commit"])
                        for k, r in archive.items()], {k: r["files"] for k, r in archive.items()})
    for row in data["projects"]:
        used["files"].update(v["sha256"] for _, v in entries(row))
    return used


def layouts():
    past = prior.layouts()
    for row in projects():
        past[row["files"]["brd"]["sha256"]] = row["patterns"]
    return past


def read_pairs(folder):
    result = {}
    for row in projects():
        pair = {k: main.read_checked(folder, row, "board." + k, row["files"][k]) for k in KINDS}
        check(main.base.patterns(pair["brd"]) == row["patterns"], "unexpected layout")
        result[row["id"]] = pair
    return result


def read_assembly(folder, row):
    return main.read_checked(folder, row, assembly_name(row), row["assembly"])


def members(row, raw):
    """Read exactly the pinned members without extracting any archive path."""
    verify_links(row)
    with ZipFile(BytesIO(raw)) as z:
        check(z.comment == row["commit"].encode("ascii"), "unexpected archive version")
        names = {}
        for item in z.infolist():
            key = item.filename.partition("/")[2]
            check(key not in names, "duplicate member")
            names[key] = item
        result = {}
        for name, entry in entries(row):
            info = names[entry["path"]]
            check(0 < info.file_size <= 5_500_000, "invalid member size")
            payload = z.read(info)
            check(digest(payload) == entry["sha256"], "unexpected content")
            result[name] = payload
        return result


def fetch(folder, verify_only=False):
    from concurrent.futures import ThreadPoolExecutor

    def get(row):
        url = f"https://codeload.github.com/{row['repo']}/zip/{row['commit']}"
        command = ["curl", "--disable", "--proto", "=https", "--fail", "--silent", "--show-error",
                   "--connect-timeout", "12", "--max-time", "70", "--retry", "2",
                   "--max-filesize", "85000000", "--url", url]
        response = subprocess.run(command, check=True, stdout=subprocess.PIPE, timeout=240)
        items = members(row, response.stdout)
        path = Path(folder) / row["id"]
        if not verify_only:
            path.mkdir(parents=True, exist_ok=True)
        for name, raw in items.items():
            local = path / name
            if not verify_only and not local.exists():
                with local.open("xb") as f:
                    f.write(raw)
            check(local.read_bytes() == raw, "local file differs")
        return len(items)

    with ThreadPoolExecutor(3) as pool:
        return sum(pool.map(get, projects()))


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("folder", type=Path)
    choice = cli.add_mutually_exclusive_group()
    choice.add_argument("--fetch", action="store_true")
    choice.add_argument("--verify-upstream", action="store_true")
    args = cli.parse_args()
    if args.fetch or args.verify_upstream:
        print("verified files", fetch(args.folder, args.verify_upstream))
    for r in projects():
        read_assembly(args.folder, r)
        read_placements(args.folder, r)
    print("verified EAGLE projects", len(read_pairs(args.folder)))
