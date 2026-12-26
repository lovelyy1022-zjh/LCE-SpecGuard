"""Offline regrading of local trial snapshots. No editor session or network calls."""
import argparse
import json

from accept import exact, grade, injected, partial_verified, report
from fixture import OUT, digest, named, read, safe
from proposal import check, open_tracks, prepare, resolve


def project(folder, name):
    check(type(name) is str and name.startswith("SpecGuard-Copy-"), "unexpected project")
    file = safe(named(folder, name) / (name + ".eprj2"))
    return digest(file.read_bytes())


def regrade(job, trial):
    obs = read(safe(job / "challenge.json"))
    broken = read(safe(job / "broken.json"))
    metadata = read(safe(job / "fixture.json"))
    check(project(job, metadata["file"]) == metadata["sha"], "input file drift")
    check(read(safe(job / "candidates.json")) == prepare(broken), "candidate drift")
    plan = resolve(broken, read(safe(trial / "proposal.json")))
    check(len(plan) == 2, "missing selection")
    edited = read(safe(trial / "edited.json"))
    again = read(safe(trial / "reopened.json"))
    result = read(safe(trial / "verdict.json"))
    check(all(result[k] is True for k in ("sourceUnchanged", "inputUnchanged", "sessionsClosed")),
          "missing source/session receipt")
    if result["testRollback"] is False:
        expected = grade(obs, broken, edited, again)
        check(result["accepted"] is True and result["applied"] == len(plan), "no acceptance")
        proof = read(safe(trial / "accepted.json"))
        check(project(trial, proof["file"]) == proof["sha"], "published file drift")
    else:
        check(result["testRollback"] is True and result["accepted"] is False
              and not (trial / "accepted.json").exists(), "bad negative control")
        injected(obs, broken)
        partial_verified(broken, plan, edited, again)
        recovered = read(safe(trial / "recovery.json"))
        exact(broken, recovered)
        states = [broken, edited["repaired"], again, recovered]
        counts = [report(s)["totalCount"] for s in states]
        check(counts == [counts[0], counts[0]-2, counts[0]-2, counts[0]], "DRC delta")
        check([len(open_tracks(s)) for s in states] == [4, 2, 2, 4], "partial write not observed")
        try:
            grade(obs, broken, edited, again)
        except ValueError as exc:
            check(str(exc) == "residual DRC", "unexpected rejection")
        else:
            raise ValueError("incomplete repair accepted")
        expected = dict(recoveryConfirmed=True, reason="residual DRC", openTracks=[4, 2, 2, 4],
                        drc=counts, erc=[s["erc"]["totalCount"] for s in states])
    check(all(result[k] == v for k, v in expected.items()), "receipt mismatch")
    return expected


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("job")
    parser.add_argument("trial")
    args = parser.parse_args()
    directory = named(OUT, args.job)
    print(json.dumps(regrade(directory, named(directory, args.trial))))
