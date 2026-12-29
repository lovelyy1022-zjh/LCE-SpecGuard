"""Post-score fault isolation on public EAGLE copies. Tests never amend blind results."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import order_trials_external as trials
import purchase as p


def check(root, run):
    originals = trials.sources(root)
    lock = trials.read(run / "lock.json")
    decisions = trials.read(run / "decisions.json")
    seal = trials.read(run / "seal.json")
    p.require(p.digest((run / "decisions.json").read_bytes()) == seal["signature"], "unsealed")
    summary = {}
    for board, pair in originals.items():
        bundle = p.load_bundle(root, board)
        data = bundle["data"]
        cam = p.assembly_parts(data["assembly"]) if "assembly" in data else None
        xy = p.placements(data["placements"]) if "placements" in data else None
        cards = p.assess(pair, bundle)
        p.require(not any(c["state"] == "proposal" for c in cards.values()), "unexpected clean write")
        conflicts = {r: row["reason"] for r, row in cards.items() if row["state"] == "conflict"}
        accepted = {r: row for r, row in cards.items() if row["state"] == "match" and r[0] == "R"}
        ctx = p.op.base._parse(pair["sch"], pair["brd"])
        tested = {}
        # Call the semantic layer directly to measure checks beyond the source digest.
        for name, options in [("wrongCase", ("ERJ-2RKF4701X",)),
                              ("wrongNominal", ("ERJ-3EKF1001V", "ERJ-3EKF1003V"))]:
            attempted = 0
            for ref, card in accepted.items():
                replacement = next(x for x in options if x != card["mpn"])
                try:
                    p.identity(ctx, ref, replacement, cam, xy)
                except ValueError as exc:
                    if name == "wrongCase":
                        p.require(str(exc) == "footprint mismatch", "package protection missing")
                    else:
                        p.require(str(exc) in {"assembly / catalog mismatch", "purchase lacks matching selection"},
                                  "nominal protection missing")
                    attempted += 1
            p.require(attempted and attempted == len(accepted), "unexpected semantic pass")
            tested[name] = attempted

        # Re-use an already graded faulty copy and deliberately corrupt only its staged PCB.
        chosen = next(h for h, name in lock["inputs"].items() if name == board and decisions[h]["actions"])
        damaged = p.read_pair(run / chosen)
        raw_reader = p.read_pair
        with TemporaryDirectory(dir=run) as folder:
            dest = Path(folder) / "reopened"
            def corrupt(staged):
                with (staged / "board.brd").open("ab") as f:
                    f.write(b"\n")
                return raw_reader(staged)
            with patch.object(p, "read_pair", side_effect=corrupt):
                try:
                    p.repair(damaged, bundle, dest)
                except ValueError as exc:
                    p.require(str(exc) == "readback drift", "wrong failure")
                else:
                    raise AssertionError("corrupt candidate accepted")
            p.require(not any(Path(folder).iterdir()), "rollback left a visible copy")
            selected = p.repair(damaged, bundle, dest)
            p.require(selected == decisions[chosen]["actions"] and
                      trials.signature(raw_reader(dest)) == decisions[chosen]["output"], "retry drift")
            p.require(raw_reader(run / chosen) == damaged, "original affected")
        summary[board] = dict(conflicts=conflicts, semantics=tested, rollback=True, retry=True)
    return summary


if __name__ == "__main__":
    cli = ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("run", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    result = check(args.source, args.run)
    trials.write(args.output, result)
    for label, row in result.items():
        print(label, len(row["conflicts"]), row["semantics"], row["rollback"], row["retry"])
