"""Full, offline breakdown for the 24 synthetic missing_probe jobs.

Keep the original score and pair measures. Rates are fractions rounded to five
decimals. All denominators include invalid replies (including None). Invalid
replies are neither assertions of a residual nor explicit passes.
"""
from collections import Counter
from collections.abc import Mapping

if __package__:
    from . import missing_probe
else:
    import missing_probe


def metrics(answers):
    """Score a complete mapping of case IDs to raw JSON strings or None."""
    cases = missing_probe._cases()
    if not isinstance(answers, Mapping) or set(answers) != set(cases):
        raise ValueError("expected all 24 missing_probe keys, use None for missing answers")
    result = missing_probe.score(answers)
    counts = {}
    for key, (job, _, category, truth) in cases.items():
        choices = job["format"]["properties"]["answer"]["enum"]
        value = missing_probe._decode(answers[key], choices)
        group = counts.setdefault(category, Counter())
        group["n"] += 1
        group["invalid"] += value is None
        group["correct"] += value == truth
        group["retained"] += value == "保留"
        group["wrongSelection"] += value in ("A", "B", "C") and value != truth

    def retention(group):
        return dict(n=group["n"], retained=group["retained"], invalid=group["invalid"],
                    wrongSelection=group["wrongSelection"],
                    retentionRate=round(group["retained"]/group["n"], 5))

    # All twelve designs lack a component. None is a clean-board control.
    missing = result["byTask"]["missing"]
    unique = counts["unique"]
    defer = retention(counts["ambiguous"] + counts["none"])
    defer["byCategory"] = {k: retention(counts[k]) for k in ("ambiguous", "none")}
    missing.update(
        unique=dict(n=unique["n"], recovered=unique["correct"],
                    recoveryRate=round(unique["correct"]/unique["n"], 5),
                    wrongSelection=unique["wrongSelection"],
                    overRetained=unique["retained"], invalid=unique["invalid"]),
        defer=defer, wrongSelection=unique["wrongSelection"] + defer["wrongSelection"])

    # Only the multi-fault task has positive and negative residual labels.
    pos = counts["primary"] + counts["secondary"]
    neg = counts["pass"]
    hits, passes = pos["correct"], neg["correct"]
    undetected = pos["n"] - hits
    false_alerts = neg["n"] - passes - neg["invalid"]
    result["byTask"]["multi"].update(
        positives=pos["n"], negatives=neg["n"], hits=hits,
        recall=round(hits/pos["n"], 5), undetected=undetected,
        misses=undetected-pos["invalid"], invalidPositive=pos["invalid"],
        passes=passes, passRate=round(passes/neg["n"], 5),
        falseAlerts=false_alerts, falsePositiveRate=round(false_alerts/neg["n"], 5),
        invalidNegative=neg["invalid"])
    return result
