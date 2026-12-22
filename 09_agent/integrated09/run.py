"""Read-only entry. Replay uses recorded service envelopes and reproduces all prompts."""
import argparse
import json
from pathlib import Path

from agent import Local, Review, digest, legacy, proto, require, save, write_run


def read(path):
    return json.loads(path.read_bytes())


class Replay:
    mode = Local.mode

    def __init__(self, folder):
        files = sorted(folder.glob("[0-9][0-9][0-9]_*.json"))
        self.records = [read(p) for p in files]
        for i, (p, row) in enumerate(zip(files, self.records), 1):
            require(p.name == f"{i:03d}_{row['label']}.json", "sequence mismatch")
        identity = self.records.pop(0)
        require(identity["label"] == "identity" and identity["status"] == 200 and
                identity["request"] is None and any(
                    m["name"] == legacy.EXPECTED_MODEL and m["digest"] == legacy.EXPECTED_DIGEST
                    for m in json.loads(identity["raw"])["models"]), "model identity mismatch")
        self.invalid = False

    def respond(self, request, label):
        self.invalid = True
        rec = self.records.pop(0)
        proto.guard(request, rec["request"])
        require(rec["label"] == label and rec["status"] == 200, "unbound response")
        response = json.loads(rec["raw"])
        require(response["model"] == legacy.EXPECTED_MODEL, "wrong model")
        require(response["done_reason"] == "stop" and response["done"] is True, "not complete")
        content = response["message"]["content"]
        self.invalid = False
        return content


def reconstruct(raw, folder):
    client = Replay(folder)
    run = Review(raw, client).review()
    require(not client.records and not client.invalid, "unmatched wire records")
    proto.guard(run, read(folder / "review.json"))
    return run


def main():
    parser = argparse.ArgumentParser(description="SpecGuard 09 只读审查")
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local", action="store_true")
    mode.add_argument("--replay", type=Path)
    args = parser.parse_args()
    raw = args.input.read_bytes()
    args.out.mkdir(parents=True, exist_ok=False)
    if args.local:
        from filter_paths import inspect_snapshot
        inspect_snapshot(raw)
        run = Review(raw, Local(args.out)).review()
    else:
        run = reconstruct(raw, args.replay)
    write_run(args.out, run)
    print(args.out / "report.md")
    return 0 if run["finalized"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
