"""Offline, aggregate-only audit of two sealed historical graph09/scale09 runs."""
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import sys

from trial_graph import HERE, OLD, LOCK, canonical, manifest, question, read, sha
from answer_scale import state_for
from cases_scale import cases as scale_cases
from pairs_graph import generate
from scale import decode, FIELDS, MODELS, OPTIONS, request
from score_graph import summarize, verify_pair
from score_scale import metrics, paired
from split_scale import WORDS, schedule
import trial_scale


def check(ok, why):
    if not ok:
        raise ValueError(why)


def reference(path, expected):
    # Pin the *published* evidence; a newly written local seal alone is insufficient.
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    check(sha256(raw).hexdigest() == expected, "published reference changed")
    return json.loads(raw)


def sealed(folder, name, report):
    file = folder / ("seal.json" if name == "measured" else "diagnostic-seal.json")
    check(sha(file) == report["seal"], "seal differs from public report")
    seal = read(file)
    check(manifest(folder / name) == seal["files"], "sealed file set or byte content changed")
    return seal


def graph_jobs(folder, public):
    lock = reference(LOCK, public["freeze"])
    seal = sealed(folder, "measured", public)
    check(seal["freeze"] == public["freeze"], "graph freeze mismatch")
    check(lock["models"] == MODELS and lock["options"] == OPTIONS, "graph model settings")
    check(manifest(folder / "inputs") == lock["inputs"], "graph inputs")
    labels = read(folder / "labels.json")
    check(canonical(labels) == lock["labels"], "graph labels")
    generated = generate(False)
    check(len(generated) == 48 and generated.keys() == labels.keys() == lock["cases"].keys(),
          "graph case set")
    jobs = []
    for k in sorted(generated):
        b, c, y = generated[k]
        if k.endswith("a"):
            verify_pair(generated[k], generated[k[:-1] + "b"])
        check(read(folder / "inputs" / (k + ".json")) == dict(board=b, scenario=c)
              and labels[k] == y, "graph generator drift")
        req = question(b, c)
        check(canonical(req) == lock["cases"][k]["requestHash"], "graph question drift")
        jobs.append((k, k[:-1], c["task"], req, y["expected"][c["ref"]], y["target"], y["scope"]))
    return jobs, lock["order"], seal


def split_jobs(folder, public, primary):
    lock = reference(trial_scale.LOCK, primary["freeze"])
    seal = sealed(folder, "diagnostic", public)
    check(lock["models"] == MODELS and lock["options"] == OPTIONS, "split model settings")
    check(sha(folder / "diagnostic-plan.json") == seal["plan"], "split plan")
    plan = read(folder / "diagnostic-plan.json")
    check(sha(folder / "seal.json") == plan["primary"] == primary["seal"]
          and read(folder / "seal.json")["freeze"] == plan["freeze"] == primary["freeze"],
          "split primary linkage")
    check(plan["script"] == public["script"]
          and plan["order"] == list(reversed(lock["order"])), "split script or model order")
    check(sha(folder / "past.json") == lock["prior"] and sha(OLD / "key.json") == lock["key"],
          "split prior or key")
    labels = read(OLD / "key.json")
    generated = scale_cases()
    check(len(generated) == 16 and generated.keys() == labels.keys() == lock["boards"].keys(),
          "split board set")
    for k, (b, c, y) in generated.items():
        meta = lock["boards"][k]
        check((b, c) == tuple(trial_scale.inputs(k, meta)) and labels[k] == y
              and canonical(request(b, c)) == meta["requestHash"], "split input drift")
    jobs = [(k + "-" + t, k, t, req, labels[k]["expected"][t], labels[k]["required"][t], None)
            for k, t, req in schedule(lock, folder)]
    check(len(jobs) == 48 and [canonical(j[3]) for j in jobs] == plan["requests"], "split requests")
    return jobs, plan["order"], seal


def answers(folder, model, jobs):
    raw, seconds = [], []
    for name, board, task, req, truth, target, scope in jobs:
        log = read(folder / (name + ".json"))
        check(canonical(log["request"]) == canonical(req), "logged request mismatch")
        reply = log["reply"]
        word = decode(model, req, reply).get("answer")
        check(word in WORDS[task], "missing or invalid sealed response")
        seconds.append(log["elapsed"])
        raw.append((board, task, truth, target, scope, word))
    return raw, seconds


def replay(raw, corrected):
    rows = []
    for board, task, truth, target, scope, word in raw:
        # Deliberate reproduction of the historical positional decoder.
        old = FIELDS[task][WORDS[task].index(word)]
        value = state_for(task, word) if corrected else old
        if corrected:
            flip = task == "ce" and word in ("禁止", "允许")
            check((value != old) == flip, "non-CE change or uncorrected CE")
            if flip:
                check(value == {"禁止": "disabled", "允许": "enabled"}[word], "CE polarity")
        pending = value in ("unknown", "invalid")
        rows.append(dict(board=board, task=task, scope=scope, answer=value, correct=value == truth,
                         fault=truth != target, pending=pending, alert=not pending and value != target))
    return rows


def summary(rows, seconds, graph):
    result = summarize(rows) if graph else dict(
        semantic=metrics(rows), medianSeconds=round(median(seconds), 3),
        byTask={t: metrics([r for r in rows if r["task"] == t]) for t in FIELDS})
    return dict(**result, seconds=round(sum(seconds), 3), calls=len(seconds),
                invalid=sum(r["answer"] == "invalid" for r in rows))


def audit(folder, public, jobs, order, seal, graph):
    sub = "measured" if graph else "diagnostic"
    published = public["arms" if graph else "models"]
    check(len(order) == 2 and set(order) == set(MODELS), "model list")
    before, times, decoded = {}, {}, {}
    for i, model in enumerate(order):
        arm = folder / sub / str(i)
        if graph:
            check(read(arm / "identity.json") == dict(model=model, digest=MODELS[model]),
                  "model identity")
        decoded[model], times[model] = answers(arm, model, jobs)
        before[model] = replay(decoded[model], False)
        check(summary(before[model], times[model], graph) == published[model],
              "historical model scores not reproduced")
    if not graph:
        check(paired(*(before[m] for m in MODELS)) == public["delta"], "split historical delta")
    models = {}
    for m in MODELS:
        after = replay(decoded[m], True)
        changed = [(a, b) for a, b in zip(before[m], after, strict=True) if a["answer"] != b["answer"]]
        models[m] = dict(changedCE=len(changed), gains=sum(b["correct"] for a, b in changed),
                         losses=sum(a["correct"] for a, b in changed),
                         before=published[m], after=summary(after, times[m], graph))
    check(sealed(folder, sub, public) == seal, "seal changed during replay")
    return dict(seal=public["seal"], verifiedFiles=len(seal["files"]), models=models)


def rescore(graph_private, scale_private):
    graph = reference(HERE / "paired.json",
                      "1460f347a43ffb61c27b6327f3228994aa871271879857b4a8c26587d35ceb0f")
    split = reference(OLD / "diagnostic.json",
                      "4c1611a763203ba6c97d88c778f7068226b8119a5473367fe65af8c233b15513")
    primary = reference(OLD / "paired.json",
                        "0c086ea8f3e6fb9c9e671bdf6df002f705f7aefe8c98b08144f318803e086e65")
    gj = graph_jobs(graph_private, graph)
    sj = split_jobs(scale_private, split, primary)
    return dict(scope="archived replies, CE decoding correction only",
                graph09=dict(freeze=graph["freeze"], **audit(graph_private, graph, *gj, graph=True)),
                scale09Diagnostic=dict(freeze=primary["freeze"],
                                       **audit(scale_private, split, *sj, graph=False)))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: rescore_ce.py GRAPH_PRIVATE SCALE_PRIVATE")
    print(json.dumps(rescore(*map(Path, sys.argv[1:])), ensure_ascii=False, sort_keys=True, indent=2))
