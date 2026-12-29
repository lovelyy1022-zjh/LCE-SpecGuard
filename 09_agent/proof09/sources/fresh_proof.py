"""Pinned EAGLE manufacturing inputs. No dependency on repair scores."""
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile
from io import BytesIO
import re
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path, PurePosixPath
import argparse
import subprocess

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "sources.json"
PIN = "065f5a04b3e038e353ccaa6edb2239612d4047f506fd20d0a64231003d819a00"
spec = spec_from_file_location("proof_prior", HERE.parents[1] / "iterate09/sources/fresh_iterate.py")
prior = module_from_spec(spec)
spec.loader.exec_module(prior)
main, extra, check, digest = prior.main, prior.extra, prior.check, prior.digest
assembly_name, entries = prior.assembly_name, prior.entries
read_assembly, read_placements = prior.read_assembly, prior.read_placements


def _safe(path):
    return path and "\\" not in path and all(t not in ("", ".", "..") for t in path.split("/"))


def verify_links(row):
    """Bind nested members to their actual public ZIP URL, never a synthetic raw URL."""
    manufacturing = row["manufacturing"]
    if "container" not in manufacturing:
        return prior.verify_links(row)
    container = manufacturing["container"]
    repo, pin = row["repo"], row["commit"]
    check(re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repo) and
          re.fullmatch(r"[0-9a-f]{40}", pin), "unversioned project")
    check(set(row["files"]) == set(prior.KINDS) and
          all(row["files"][k]["path"] == row["stem"] + "." + k for k in prior.KINDS),
          "different drawings")
    check(container["path"].lower().endswith(".zip"), "invalid manufacturing archive")
    for ref in [container, *row["files"].values()]:
        url = main.base.prev.reference(repo, pin, ref["path"], b"")["url"]
        check(ref["url"] == url and _safe(ref["path"]) and re.fullmatch("[0-9a-f]{64}", ref["sha256"]),
              "bad source reference")
    check(manufacturing["kind"] in {"assembly", "supplier"} and len(manufacturing["proofs"]) == 1,
          "missing assembly evidence")
    proof = manufacturing["proofs"][0]
    bill = PurePosixPath(row["assembly"]["path"])
    stem = PurePosixPath(row["stem"]).name
    if manufacturing["kind"] == "supplier":
        expected = main.base.prev.reference(repo, pin, bill.as_posix(), b"")["url"]
        check(bill.stem.startswith(stem) and "order" in bill.stem.lower() and
              bill.suffix == ".csv" and _safe(row["assembly"]["path"]) and
              row["assembly"]["url"] == expected and
              re.fullmatch("[0-9a-f]{64}", row["assembly"]["sha256"]) and
              not row["placement"] and proof["path"] == stem + ".GTL", "order binding")
    elif bill.parent.name != "Assembly":
        check(not row["placement"] and bill.name == stem + "_bom.csv" and
              "_to_assembler_" in container["path"] and proof["path"] == stem + ".top",
              "missing assembler package")
    else:
        check(bill.stem == stem and bill.suffix == ".txt" and
              re.search(r"(?i)\.gbr$", proof["path"]), "missing assembly or copper proof")
    check(set(row["placement"]) <= set(prior.SIDES), "unsupported side")
    for side, item in row["placement"].items():
        check(item["path"] == (bill.parent / f"PnP_{stem}_{side}.txt").as_posix(),
              "placement does not match assembly")
    inside = [] if manufacturing["kind"] == "supplier" else [row["assembly"]]
    for ref in [*inside, *row["placement"].values(), proof]:
        check(ref["url"] == container["url"] and _safe(ref["path"]) and
              re.fullmatch("[0-9a-f]{64}", ref["sha256"]), "unbound archive member")


def _bytes(z, item):
    name = item["path"]
    entry = z.getinfo(name)
    check(0 < entry.file_size <= 5_500_000, "unexpected member size")
    payload = z.read(entry)
    check(digest(payload) == item["sha256"], "unexpected content")
    return payload


def members(row, raw):
    """Do not extract ZIP paths to disk. Pin the outer commit and all input bytes."""
    if "container" not in row["manufacturing"]:
        return prior.members(row, raw)
    verify_links(row)
    with ZipFile(BytesIO(raw)) as outer:
        check(outer.comment == row["commit"].encode("ascii"), "unexpected archive version")
        names = {}
        for info in outer.infolist():
            key = info.filename.partition("/")[2]
            check(key not in names, "duplicate member")
            names[key] = info.filename

        def read(ref):
            return _bytes(outer, dict(ref, path=names[ref["path"]]))

        files = {"board." + ext: read(ref) for ext, ref in row["files"].items()}
        with ZipFile(BytesIO(read(row["manufacturing"]["container"]))) as inner:
            records = inner.namelist()
            check(len(records) == len(set(records)) and len(records) <= 500,
                  "duplicate or excessive manufacturing members")
            if row["manufacturing"]["kind"] == "supplier":
                files[assembly_name(row)] = read(row["assembly"])
            else:
                files[assembly_name(row)] = _bytes(inner, row["assembly"])
            for side, ref in row["placement"].items():
                files[side + ".txt"] = _bytes(inner, ref)
            _bytes(inner, row["manufacturing"]["proofs"][0])
        return files


@lru_cache(maxsize=1)
def _history():
    return prior.exclusions(), prior.layouts()


def history():
    """Keep the cached exclusion ledger isolated from per-cohort mutation."""
    used, known = _history()
    return {k: set(v) for k, v in used.items()}, {k: dict(v) for k, v in known.items()}


def projects():
    data = extra.checked(MANIFEST, PIN)
    used, known = history()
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
              2 <= st["matched"] <= st["eligible"] and
              st["eligible"] <= st["assemblyRefs"] <= st["components"], "eligibility mismatch")
        screened = data["screened"][row["repo"].casefold()]
        check(screened["commit"] == row["commit"] and all(
              screened["files"][ref["path"]] == ref["sha256"] for ref in row["files"].values()),
              "archive inventory drift")
        main.exclude(row, used, owners, known)
    return rows


def exclusions():
    data = extra.checked(MANIFEST, PIN)
    archive = data["screened"]
    used = extra.extend(history()[0], [dict(repo=k, commit=r["commit"])
                        for k, r in archive.items()], {k: r["files"] for k, r in archive.items()})
    for row in data["projects"]:
        used["files"].update(v["sha256"] for _, v in entries(row))
    return used


def layouts():
    past = history()[1]
    for row in projects():
        past[row["files"]["brd"]["sha256"]] = row["patterns"]
    return past


def read_pairs(folder):
    result = {}
    for row in projects():
        pair = {k: main.read_checked(folder, row, "board." + k, row["files"][k])
                for k in prior.KINDS}
        check(main.base.patterns(pair["brd"]) == row["patterns"], "unexpected layout")
        result[row["id"]] = pair
    return result


def save_verified(folder, row, payloads, verify_only):
    dest = Path(folder) / row["id"]
    if not verify_only:
        dest.mkdir(parents=True, exist_ok=True)
    for name, raw in payloads.items():
        local = dest / name
        if not verify_only and not local.exists():
            with local.open("xb") as f:
                f.write(raw)
        check(local.read_bytes() == raw, "local file differs")
    return len(payloads)


def fetch(folder, verify_only=False):
    """Process only pinned archive members and never replace existing files."""
    def get(row):
        url = f"https://codeload.github.com/{row['repo']}/zip/{row['commit']}"
        command = ["curl", "--disable", "--proto", "=https", "--fail", "--silent", "--show-error",
                   "--connect-timeout", "12", "--max-time", "70", "--retry", "2",
                   "--max-filesize", "85000000", "--url", url]
        response = subprocess.run(command, check=True, stdout=subprocess.PIPE, timeout=240)
        return save_verified(folder, row, members(row, response.stdout), verify_only)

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
