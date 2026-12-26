"""Two-stage local CLI. Never opens a user-supplied design or forwards model text to JS."""
import argparse
import json
from pathlib import Path
import re

from fixture import OUT, LcedaCli, challenge, clone, digest, named, read, safe, save, sessions, stock, visit
from proposal import check, open_tracks, prepare, reference, resolve
from accept import exact, grade, injected, partial_verified, report


def verify_source(job, cli):
    metadata = read(safe(job / "fixture.json"))
    label = metadata["file"]
    check(re.fullmatch("SpecGuard-Copy-[a-f0-9]{10}", label), "file mismatch")
    path = safe(job / label / (label + ".eprj2"))
    data = path.read_bytes()
    check(metadata["closed"] is True and digest(data) == metadata["sha"], "copy changed")
    archive, _ = stock(cli, metadata["sample"])
    check(digest(archive.read_bytes()) == metadata["source"], "archive changed")
    return data


def apply(job, trial, proposal, test_rollback=False):
    broken = read(safe(job / "broken.json"))
    check(prepare(broken) == read(safe(job / "candidates.json")), "candidate drift")
    plan = resolve(broken, proposal)
    if not plan:
        return dict(accepted=False, reason="escalated", applied=0)
    obs = read(safe(job / "challenge.json"))
    injected(obs, broken)
    trial.mkdir()
    save(trial / "proposal.json", proposal)
    cli = LcedaCli(tmp=trial / "cli")
    data = verify_source(job, cli)
    stage = clone(trial, data)

    def planner(live):
        exact(broken, live)
        current = resolve(live, proposal)
        return current[:1] if test_rollback else current

    print(job.name, trial.name, "editing", flush=True)
    edited = visit(cli, stage, "bridge", planner=planner)
    save(trial / "edited.json", edited)
    print(job.name, trial.name, "reopening", flush=True)
    again = visit(cli, stage, "inspect")
    save(trial / "reopened.json", again)
    try:
        verdict = grade(obs, broken, edited, again)
        check(not test_rollback, "negative control accepted")
        verdict.update(accepted=True, applied=len(plan))
    except ValueError as exc:
        # Copy-on-write. Keep rejected files isolated. Reopen a fresh copy of the
        # original bytes to prove recovery, never replacing the input or a live file.
        print(job.name, trial.name, "recovery", str(exc), flush=True)
        recovery = clone(trial, data)
        check(digest(recovery.read_bytes()) == digest(data), "restore failed")
        recovered = visit(cli, recovery, "inspect")
        save(trial / "recovery.json", recovered)
        exact(broken, recovered)
        if test_rollback:
            partial_verified(broken, plan, edited, again)
        states = [broken, edited["repaired"], again, recovered]
        verdict = dict(accepted=False, applied=0, reason=str(exc), recoveryConfirmed=True,
                       openTracks=[len(open_tracks(s)) for s in states],
                       drc=[report(s)["totalCount"] for s in states],
                       erc=[s["erc"]["totalCount"] for s in states])
    check(verify_source(job, cli) == data, "input drift")
    sessions(cli)
    verdict.update(sourceUnchanged=True, inputUnchanged=True, sessionsClosed=True,
                   testRollback=test_rollback, releaseReady=False)
    if verdict["accepted"]:
        save(trial / "accepted.json", dict(file=stage.parent.name, sha=digest(stage.read_bytes())))
    save(trial / "verdict.json", verdict)
    return verdict


def main():
    parser = argparse.ArgumentParser()
    subs = parser.add_subparsers(dest="op", required=True)
    prep = subs.add_parser("prepare")
    prep.add_argument("job")
    prep.add_argument("--sample", type=int, required=True, choices=[1, 3])
    run = subs.add_parser("apply")
    run.add_argument("job")
    run.add_argument("--trial", required=True)
    group = run.add_mutually_exclusive_group(required=True)
    group.add_argument("--proposal", type=Path)
    group.add_argument("--auto", action="store_true", help="development reference selector")
    run.add_argument("--test-rollback", action="store_true", help="intentionally apply only the first bridge")
    args = parser.parse_args()
    job = named(OUT, args.job)
    if args.op == "prepare":
        challenge(job, args.sample)
        broken = read(job / "broken.json")
        injected(read(job / "challenge.json"), broken)
        save(job / "candidates.json", prepare(broken))
        return
    if args.auto:
        proposal = reference(read(safe(job / "broken.json")))
    else:
        path = args.proposal.absolute()
        check(safe(path).parent == job and path.suffix == ".json" and path.stat().st_size <= 4096,
              "expected a local proposal file in the challenge directory")
        proposal = read(path)
    result = apply(job, named(job, args.trial), proposal, args.test_rollback)
    print(json.dumps(result))
    if args.test_rollback:
        check(result.get("recoveryConfirmed") and result["openTracks"] == [4, 2, 2, 4],
              "negative control failed")
    elif not result["accepted"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
