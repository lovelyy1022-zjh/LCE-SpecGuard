"""After-seal analysis. No decisions or receipts are written to the blind workspace."""
from collections import Counter
from pathlib import Path
import argparse
import json

from single_inputs import b, read, sha, obj, digest, check, HERE
from publish_challenge import gather, restored
import view_order


def decision(state):
    cards = view_order.inspect(state)
    selected = [r for r, row in cards.items() if row["discrepancy"]]
    candidate = view_order.preview(state, selected) if selected else None
    return selected, cards, candidate


def score(states):
    counts = Counter()
    for data, target, doc in states:
        selected, cards, candidate = decision(data)
        actual = set(selected)
        counts.update(cases=1, locations=len(target), proposed=len(actual),
                      matches=len(actual & target), extra=len(actual-target),
                      withManufacturer=sum(cards[r]["manufacturerPresent"] for r in actual),
                      correct=sum(restored(candidate, doc, r) for r in actual & target))
    return dict(counts)


def evaluate(root):
    challenge = gather(root)
    pairs = obj(HERE/"challenge.json")
    check(pairs["source"]==sha((root/"locked.json").read_bytes()),"source drift")
    hashes = {r["sha"] for r in pairs["rows"]}
    check(len(challenge)==len(hashes) and hashes=={
        sha(b._pack([sha(data[k]) for k in b._EXT])) for _,_,_,data,_ in challenge},
        "challenge replay differs")
    result = {"challenge":score((data, {r}, b._parse(gold)) for _,r,_,data,gold in challenge)}
    manifest = obj(root/"truth"/"manifest.json")
    docs = {o:b._parse(b._seal_read(root/"truth"/"originals"/o,files))
            for o, files in manifest["originals"].items()}
    labels = manifest["cases"]
    for group in ("main", "residual"):
        result[group] = score((read(root/"inbox"/k),
                  {t.split(":",1)[1] for t in x["sites"] if t.startswith("common:")},
                  docs[x["origin"]]) for k,x in labels.items() if x["group"]==group)
    return dict(stage="development only after disclosure", seal=pairs["source"],
                code={n:digest(HERE/n) for n in ("view_order.py","publish_order.py")},
                results=result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    cli.add_argument("output", type=Path)
    args = cli.parse_args()
    report = evaluate(args.root)
    with args.output.open("x", encoding="utf8", newline="\n") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    print(report["results"])
