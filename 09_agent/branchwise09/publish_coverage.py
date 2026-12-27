"""Post-score coverage of ordering information at injected synchronous value faults."""
from pathlib import Path
from collections import Counter
import argparse
from branch_inputs import b, read, check, obj, sha, analyze
from fresh_branch import manufacturer_info
from nominal_proof import _attribute, _decode


def coverage(root):
    ledger = obj(root/"branch-report.json")
    check(sha((root/"locked.json").read_bytes()) == ledger["seal"], "decision mismatch")
    result = Counter()
    unique = set()
    pending = []
    for item in ledger["rows"]:
        if item["group"] != "main" or not item["commonFault"]:
            continue
        ref, = [s[7:] for s in item["truth"] if s.startswith("common:")]
        data = read(root/"inbox"/item["id"])
        check(sha(b._pack([sha(data[k]) for k in b._EXT]))[:24] == item["id"], "mutated input")
        _, parts, doc = analyze(data)
        code = manufacturer_info(doc).get(ref)
        result["cases"] += 1
        result["uniqueAfter"] += bool(item["proofs"].get(ref, {}).get("unique"))
        unique.add((item["board"], ref))
        if not code:
            result["noSourceCode"] += 1
            continue
        nodes = (doc["sch"].find(".//parts/part[@name='"+ref+"']"),
                 doc["brd"].find(".//elements/element[@name='"+ref+"']"))
        keys = {"MPN","MFG#","MANUFACTURERPARTNUMBER","MANUFACTURERPART#",
                "MFRPARTNUMBER","MFPN","MANUFACTURERPARTNO"}
        codes = [_attribute(node, keys) for node in nodes]
        makers = [_attribute(node, {"MF","MFR","MFG","MANUFACTURER"}) for node in nodes]
        if any(c != {code} for c in codes):
            result["missingPairedCode"] += 1
            if codes[1] == {code} and not codes[0]:
                result["pcbOnly"] += 1
                if len(makers[1]) == 1:
                    decoded = _decode(parts[ref]["kind"], next(iter(makers[1])), code)
                    if decoded:
                        pending.append((item["id"], item["board"], ref, decoded[2]))
        elif not all(makers) or len(set.union(*makers)) != 1:
            result["missingPairedMaker"] += 1
        elif not _decode(parts[ref]["kind"], next(iter(makers[0])), code):
            result["unhandledFormat"] += 1
        else:
            result["needsBindingAndOperatingChecks"] += 1
    result["independentSites"] = len(unique)
    # Diagnostic only. Score the one-sided hints after collecting them. They
    # did not enter the frozen proof, generate previews or authorize writes.
    from nominal_proof import rated
    labels = obj(root/"truth"/"manifest.json")
    check(sha((root/"truth"/"manifest.json").read_bytes()) == obj(root/"freeze.json")["seal"],
          "manifest mismatch")
    originals = {}
    result["singleSideDecoded"] = len(pending)
    result["decodedSites"] = len({(board, ref) for _, board, ref, _ in pending})
    result["decodedBoards"] = len({board for _, board, _, _ in pending})
    for key, board, ref, q in pending:
        origin = labels["cases"][key]["origin"]
        if origin not in originals:
            pair = b._seal_read(root/"truth"/"originals"/origin, labels["originals"][origin])
            originals[origin] = analyze(pair)[1]
        part = originals[origin][ref]
        result["matchesNominal"] += all(
            (value := rated(part[side], part["kind"])) and value[0] == q
            for side in ("sch","pcb"))
    return dict(result)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("root", type=Path)
    print(coverage(cli.parse_args().root))
