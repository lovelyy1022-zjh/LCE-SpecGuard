"""Offline veto-only diagnostic. Reopen all C outputs and lock the vetoes before scoring."""
import argparse
from guarded import unresolved, check, obj, save, read, stamp, Path
from staged_batch import seal, digest
from stage_recount import summary


def rerun(main, out, workers=4):
    frozen = seal(main, workers)
    out.mkdir()
    cases = {}
    for key in sorted(frozen["jobs"]):
        path = main/"trials"/key/"C"
        log = obj(path/"audit.json")
        extra = []
        if log["written"]:
            data = read(path/"accepted")
            check(stamp(data) == log["files"], "candidate drift")
            extra = unresolved(data, log["edits"])
        cases[key] = extra
    save(out/"vetoes.json", cases)
    src = obj(main/"report.json")
    check(src["lock"] == digest(main/"locked.json") and summary(src["rows"]) == src["summary"],
          "wrong report")
    affected = []
    for r in src["rows"]:
        if cases[r["id"]]:
            a = r["C"]
            check(a["written"], "not accepted")
            affected.append(dict(id=r["id"], group=r["group"], priorOK=a["ok"]))
            a.update(written=False, ok=False, commonWritten=0, reasons=cases[r["id"]])
    after = summary(src["rows"])
    result = dict(phase="post-unseal diagnostic", arm="C", lock=src["lock"],
                  decisions=digest(out/"vetoes.json"), blocked=affected,
                  groups={k: after[k]["C"] for k in ("main", "triple", "residual")})
    save(out/"diagnostic.json", result)
    print(result["groups"]["main"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("main", type=Path)
    p.add_argument("out", type=Path)
    rerun(**vars(p.parse_args()))
