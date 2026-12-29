"""Strict extension from two additional projects. Use the exact same challenge and scoring rules."""
import argparse
from pathlib import Path
import subprocess
import challenge_proof09 as challenge
from challenge_proof09 import sources as source, check, digest, obj, save, b, classes


HERE = Path(__file__).resolve()
STUDY = HERE.parents[1]/"09_agent"/"proof09"
PINS = {"strict": "461fb19e0b2c78368981e5f2c50819040bb54528bf8097a8c9d5249d1c5e6190",
        "strict2": "65fc538940ec783d6fdbccc3c99b8ca29ba8e8dfea5b7e87e91fb1c32dd10405"}


def projects():
    data = obj(STUDY/"sources"/"supplement.json")
    check({r["id"]:source.extra.canonical(r) for r in data} == PINS and len(data) == 2,
          "wrong supplementary records")
    used, known = source.exclusions(), source.layouts()
    owners = source.main.base.historical_owners(used)
    for row in data:
        source.verify_links(row)
        source.main.exclude(row, used, owners, known)
    return data


def exclusions():
    """Include screened repositories, even when not selected, in subsequent holdouts."""
    extra = source.extra
    screened = extra.checked(STUDY/"sources"/"extra-screened.json",
                             "74d99b5cc2a157436a40de769f8a5606b33695ec5ece7b5a986a6eb1d8b7a4ea")
    updated = extra.extend(source.exclusions(),
                           [dict(repo=k, commit=v["commit"]) for k, v in screened.items()],
                           {k:v["files"] for k,v in screened.items()})
    for row in projects():
        item = screened[row["repo"].casefold()]
        check(item["commit"] == row["commit"] and all(
              item["files"][ref["path"]] == ref["sha256"] for ref in row["files"].values()),
              "screen drift")
        updated["files"].update(entry["sha256"] for _,entry in source.entries(row))
    return updated


def layouts():
    known = source.layouts()
    for row in projects():
        known[row["files"]["brd"]["sha256"]] = row["patterns"]
    return known


def inputs(folder, row, fetch=False):
    if fetch:
        url = "https://codeload.github.com/{}/zip/{}".format(row["repo"], row["commit"])
        response = subprocess.run(["curl","--disable","--proto","=https","--fail","--silent",
                                   "--show-error","--connect-timeout","12","--max-time","70","--retry","2",
                                   "--max-filesize","85000000","--url",url],capture_output=True,check=True,timeout=240)
        source.save_verified(folder, row, source.members(row, response.stdout), False)
    pair = {k:source.main.read_checked(folder,row,"board."+k,row["files"][k]) for k in source.prior.KINDS}
    check(source.main.base.patterns(pair["brd"]) == row["patterns"], "different layout")
    doc = b._parse(pair)
    flags = classes(doc)
    targets = b._targets(doc)
    check(len(targets) == row["structure"]["eligible"] and sum(flags[r]["templateFree"] for r in targets) == 1, "changed stratum")
    return row["id"], pair, source.read_assembly(folder,row), source.read_placements(folder,row), row["commit"]


def binding():
    return dict(revision=digest(HERE), project=source.extra.canonical(projects()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument("mode", choices=["freeze","solve","grade"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--sources", type=Path)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    mark = args.root/"source-proof.json"
    if args.mode == "freeze":
        record = binding()
        challenge.freeze(args.root,[inputs(args.sources, row, args.fetch) for row in projects()],set())
        save(mark,record)
    else:
        check(obj(mark) == binding(), "source proof changed")
        if args.mode == "solve":
            challenge.seal(args.root,True)
        else:
            challenge.grade(args.root)
