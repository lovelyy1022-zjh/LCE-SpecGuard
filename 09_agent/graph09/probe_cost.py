"""Offline USD estimates from gpt_probe report.json. No budget enforcement."""
import argparse
from decimal import Decimal, InvalidOperation, localcontext
import json
from pathlib import Path
import re


def _check(ok):
    if not ok:
        raise ValueError("invalid or inconsistent gpt_probe report")


def _unique(items):
    obj = dict(items)
    _check(len(items) == len(obj))
    return obj


def _price(value):
    try:
        price = Decimal(str(value))
    except InvalidOperation:
        raise ValueError("invalid price or multiplier") from None
    if (not price.is_finite() or price < 0 or len(price.as_tuple().digits) > 24
            or not -24 <= price.as_tuple().exponent <= 12):
        raise ValueError("expected a nonnegative finite price or multiplier")
    return price


def _count(obj, key):
    value = obj.get(key)
    _check(type(value) is int and 0 <= value <= 10**12)
    return value


def estimate(report, input_usd, output_usd, multiplier=1):
    """Prices per million tokens. Unfinished probes show only the recorded subtotal."""
    if isinstance(report, (str, Path)):
        report = json.loads(Path(report).read_bytes(), object_pairs_hook=_unique)
    _check(isinstance(report, dict) and report.get("mode") == "external")
    _check(report.get("suite", "graph") == "graph")
    ip, op, factor = map(_price, (input_usd, output_usd, multiplier))
    if not factor:
        raise ValueError("multiplier must be positive")
    planned = _count(report, "requests")
    tried = _count(report, "attempted")
    _check(2 <= planned <= 48 and planned == 2 * _count(report, "pairs") and 1 <= tried <= planned)
    limit, remainder = divmod(_count(report, "maxCompletionTokens"), planned)
    _check(not remainder and 16 <= limit <= 1024)
    done = report.get("complete")
    replies = report.get("responses")
    _check(type(done) is bool and report.get("usageKnown") is done and isinstance(replies, dict))
    n = len(replies)
    _check((done and n == tried == planned) or (not done and n == tried - 1))
    reused = 0
    if "reusedRequests" in report or "newAttempts" in report:
        reused = _count(report, "reusedRequests")
        _check(reused == 0 or (reused == 2 and planned == 48 and n >= reused))
        _check(_count(report, "newAttempts") == tried - reused > 0)
        for field, expected in (("plannedNewRequests", planned-reused),
                                ("maxNewCompletionTokens", (planned-reused)*limit)):
            if field in report:
                _check(_count(report, field) == expected)
    # Response totals already include the original probe once.
    prompt = completion = 0
    for key, row in replies.items():
        _check(isinstance(key, str) and re.fullmatch(r"g(0[1-9]|1\d|2[0-4])[ab]", key)
               and isinstance(row, dict))
        prompt += _count(row, "prompt_tokens")
        produced = _count(row, "completion_tokens")
        _check(produced <= limit)
        completion += produced
    _check(prompt == _count(report, "promptTokens") and completion == _count(report, "completionTokens"))
    if done:
        _check(all(key[:-1] + side in replies for key in replies for side in "ab"))
    with localcontext() as ctx:
        ctx.prec = 128
        subtotal = (ip * prompt + op * completion) * factor / 1_000_000

        def projected(count):
            if not done:
                return None
            if count == n:
                return format(subtotal, "f")
            if not count:
                return "0"
            amount = subtotal * count / n
            return format(amount, ".24g")

        return dict(usageKnown=done, attempted=tried, reusedRequests=reused,
                    recordedCalls=n, recordedUSD=format(subtotal, "f"),
                    estimatedSpentUSD=projected(n), projected48USD=projected(48),
                    remainingUSD=projected(48 - n), inputUSDPerMillion=str(ip),
                    outputUSDPerMillion=str(op), multiplier=str(factor),
                    note="Estimates assume constant average usage, rates and multiplier for 48 "
                         "questions. Reused calls included once. Failed call charges are unknown. "
                         "No spending cap is enforced.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("report", type=Path)
    parser.add_argument("--input-usd", required=True, help="USD per million input tokens")
    parser.add_argument("--output-usd", required=True, help="USD per million output tokens")
    parser.add_argument("--multiplier", default="1")
    args = parser.parse_args()
    try:
        result = estimate(args.report, args.input_usd, args.output_usd, args.multiplier)
    except (ValueError, OSError, RecursionError):
        parser.error("check report, input/output rates and multiplier")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
