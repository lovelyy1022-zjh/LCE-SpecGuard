"""Post-grade diagnostics only. Never submit requests or change a frozen decision."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path
import re

# Deliberately liberal screening. A part code, a pin label or a net containing
# such a token can be unrelated to a passive value. The pattern cannot exclude encoded markings.
MAG = r"(?:\d+(?:\.\d+)?|\.\d+)"
UNIT = r"(?:[RKM]\d*(?:OHMS?|Ω)?|OHMS?|Ω|[PNUµμM]F?|[PNUµμ]\d+F?|F|MEG)"
MARK = re.compile(r"(?<![0-9.])" + MAG + r" *" + UNIT + r"(?![A-Z0-9])", re.I)
FORBIDDEN = re.compile(r"key|secret|password|token|bearer|auth|private|sk[-_]|gh[pousr]_|"
                       r"api|pat_|[a-f0-9]{12}|[a-z0-9]{22}|https?[:/]", re.I)
FIELD = ("linkName", "linkMark", "linkPin", "linkNet", "targetNet", "neighborNet")
MODES = ("actual", "requireAny", "requireAnyEdited", "requireAllEdited")


def check(value, label):
    if not value:
        raise ValueError(label)


def read(path):
    return json.loads(path.read_bytes())


def printable(name):
    # Do not send or persist raw labels. Console inspection is limited to short,
    # printable electrical labels with no credentials, identifiers or paths.
    return (len(name) <= 42 and bool(re.fullmatch(r"[a-zA-Z0-9_+.$!()#%*Ωμµ -]+", name))
            and not FORBIDDEN.search(name) and bool(MARK.search(name)))


def signals(packet):
    for name, value, pins in packet["links"]:
        yield "linkName", name
        yield "linkMark", value
        for pin, net in pins:
            yield "linkPin", pin
            yield "linkNet", net
    for field, kind in (("targets", "targetNet"), ("neighbors", "neighborNet")):
        for _, _, nets in packet[field]:
            for name in nets:
                yield kind, name


class Screening:
    def __init__(self):
        self.totals = Counter()
        self.hits = Counter()
        self.names = defaultdict(set)
        self.cases = defaultdict(set)
        self.requests = defaultdict(set)

    def add(self, key, stage, packet):
        for kind, name in signals(packet):
            check(isinstance(name, str), "unexpected label type")
            self.totals[kind] += 1
            if MARK.search(name):
                self.hits[kind] += 1
                self.names[kind].add(name)
                self.cases[kind].add(key)
                self.requests[kind].add((key, stage))

    def stats(self):
        return dict(affectedCases=len(set().union(*self.cases.values())),
                    affectedRequests=len(set().union(*self.requests.values())),
                    distinctNames=len(set().union(*self.names.values())),
                    fields={field: dict(scanned=self.totals[field], hits=self.hits[field],
                                        unique=len(self.names[field]), cases=len(self.cases[field]))
                            for field in FIELD})


def compare_views(folder, row, inspect):
    pairs = [{ext: (folder / name / ("board." + ext)).read_bytes() for ext in ("sch", "brd")}
             for name in ("control", "candidate")]
    identical = pairs[0] == pairs[1]
    old = inspect(pairs[0])
    new = old if identical else inspect(pairs[1])
    same_message = old[0] == new[0]
    same_screen = old[1] == new[1]
    same = same_message and same_screen
    check(row["shared"] == identical, "review sharing mismatch")
    check(old[0] == (folder / "audit").read_bytes(), "audit projection mismatch")
    if not identical:
        check(new[0] == (folder / "post").read_bytes(), "post projection mismatch")
    difference = any(row["previousCandidate"][f] != row["candidate"][f] for f in ("ok", "strict"))
    check(not identical or not difference, "identical candidates with conflicting grades")
    return Counter(paired=1, identical=int(identical), shared=int(identical), projectionOnly=int(same and not identical),
                   promptSameScreenDifferent=int(same_message and not same_screen),
                   sharedGradeDifference=int(identical and difference), separate=int(not identical))


def coverage(row, touched):
    simulated = row["sweep"]
    complete = {x["ref"] for x in simulated if x["complete"] and not x["violation"]}
    valid = {x["ref"] for x in simulated if x["ref"] in complete and x["constrained"]}
    return dict(actual=True, requireAny=bool(valid), requireAnyEdited=bool(valid & touched),
                requireAllEdited=bool(touched) and touched <= valid,
                noSimulation=not simulated, responseOnly=bool(complete) and not valid)


def rates(rows, withheld):
    approved = [r for r in rows if r["final"]["written"] and r["id"] not in withheld]
    good = {r["id"] for r in rows if r["candidate"]["ok"] and r["truth"]}
    writes = {r["id"] for r in approved}
    den = sum(bool(r["truth"]) for r in rows)
    bad = sum(not r["final"]["ok"] for r in approved)
    restored = len(good & writes)
    return dict(writes=len(writes), restored=restored, misrepairs=bad, faults=den,
                correctCandidates=len(good), wronglyRejected=len(good - writes),
                withheldCorrect=len(good & withheld), withheldBad=len(withheld - good),
                misrepairPct=round(100 * bad / len(writes), 4) if writes else None,
                endToEndPct=round(100 * restored / den, 4) if den else None,
                falseRejectPct=round(100 * len(good - writes) / len(good), 4) if good else None)


def group(rows, touches):
    rejected = {name: set() for name in MODES}
    counters = {}
    for name in ("overrides", "uncertain", "uncertainOnly"):
        counters[name] = Counter(cases=0, correct=0, bad=0, requireAny=0, requireAnyEdited=0,
                                 requireAllEdited=0, noSimulation=0, responseOnly=0)
    for r in rows:
        if not r["final"]["written"] or r["rawAccepted"]:
            continue
        check(r["dissent"] and all(x["cleared"] for x in r["dissent"]), "unresolved objection")
        sites = {x["site"] for x in r["dissent"]}
        status = coverage(r, touches[r["id"]])
        for name, include in (("overrides", True), ("uncertain", "uncertain" in sites),
                              ("uncertainOnly", sites == {"uncertain"})):
            if include:
                counters[name].update(cases=1, correct=int(r["final"]["ok"]), bad=int(not r["final"]["ok"]))
                for key in status:
                    if key != "actual":
                        counters[name][key] += int(status[key])
        if "uncertain" in sites:
            for mode in MODES:
                if not status[mode]:
                    rejected[mode].add(r["id"])
    return dict(support={k: dict(v) for k, v in counters.items()},
                counterfactual={k: rates(rows, v) for k, v in rejected.items()})


def audit(root, report, inspect):
    check(sha256((root / "sealed.json").read_bytes()).hexdigest() == report["seal"], "seal mismatch")
    rows = report["rows"]
    check(read(root / "results.json")["rows"] == rows, "not the graded report")
    check(len({r["id"] for r in rows}) == len(rows), "duplicate cases")
    scans = {key: Screening() for key in ("all", "main", "residual")}
    requests = Counter()
    shared = defaultdict(Counter)
    touches = {}
    for r in rows:
        key = r["id"]
        check(re.fullmatch("[a-f0-9]{24}", key) and r["group"] in ("main", "residual"), "case key")
        working = root / "working" / key
        revised = root / "revised" / key
        batches = {batch["stage"] for batch in r["batches"]}
        check(batches == {s for s in r["usage"] if s.startswith("board")}, "batch coverage")
        for batch in r["batches"]:
            stage = batch["stage"]
            check(re.fullmatch("board0[0-3]", stage), "batch name")
            raw = (working / stage).read_bytes()
            receipt = read(root / (stage + "-receipts") / (key + ".json"))
            check(sha256(raw).hexdigest() == receipt["hash"], "receipt digest")
            packet = json.loads(json.loads(raw)["messages"][1]["content"])
            check(sorted(item[0] for item in packet["targets"]) == batch["targets"], "wrong targets")
            for subset in ("all", r["group"]):
                scans[subset].add(key, stage, packet)
                requests[subset] += 1
        if r["previousCandidate"]["written"] and r["candidate"]["written"]:
            stats = compare_views(revised, r, inspect)
            for subset in ("all", r["group"]):
                shared[subset].update(stats)
        else:
            check(not r["shared"], "shared review without two candidates")
        if r["final"]["written"] and not r["rawAccepted"]:
            plan = read(revised / "staged.json")["new"]
            check(plan["operating"] == r["sweep"], "operating records")
            touches[key] = set(plan["touched"])
    output = dict(seal=report["seal"])
    for key, scan in scans.items():
        selected = rows if key == "all" else [r for r in rows if r["group"] == key]
        output[key] = dict(requests=requests[key], labels=scan.stats(),
                           sharing=dict(shared[key]), **group(selected, touches))
    return output, {n for names in scans["all"].names.values() for n in names if printable(n)}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    for key in ("root", "report", "output"):
        cli.add_argument(key, type=Path)
    args = cli.parse_args()
    from limit_driver import chain, checklock, final_snapshot
    from limit_score import verify_report
    data = read(args.report)
    verify_report(data)
    check(read(args.root / "sealed.json") == final_snapshot(args.root), "sealed files changed")
    for second in (False, True):
        checklock(args.root, second)
    output, names = audit(args.root, data, chain.inspection)
    with args.output.open("x", encoding="utf8") as stream:
        json.dump(output, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write("\n")
    for name in sorted(names):
        print(name)


if __name__ == "__main__":
    main()
