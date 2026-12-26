"""Local read-only circuit inspection. No network, no in-place edits.

Only a new folder explicitly requested by the operator can receive an output.
The research benchmark uses its separately frozen publication criteria.
"""
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse
import json

from field_facts import analyze, decide, read
from field_repair import publish
from field_request import dump, payload, sol
from postcheck import measured, release_holds
from hashlib import sha256


def review(pair, receipt=None, destination=None, trusted_schematic=False):
    facts,parts,_ = analyze(pair)
    request = sha256(payload(facts)).hexdigest()
    answer = None
    if receipt is not None:
        if receipt.get("hash")!=request or receipt.get("model")!=sol.MODEL:
            raise ValueError("receipt does not match this board")
        answer = receipt["answer"]
    a = answer or dict(rules=[],alerts=[],function="")
    findings,checks,uncertain = decide(facts,parts,a)
    result = dict(request=request,function=a["function"],alerts=sorted(findings),checks=checks,
                  pending=uncertain,measurements=measured(parts,a["rules"]),copied=False)
    if destination is None or not findings:
        return result
    if not answer or uncertain or any(v is None for v in findings.values()):
        result["pending"].append("insufficient repair evidence")
        return result
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    if not trusted_schematic and any(x.startswith(("open:","value:")) for x in findings):
        result["pending"].append("source authority unverified")
        return result
    with TemporaryDirectory(dir=destination.parent) as temp:
        work = Path(temp)/"copy"
        decision = publish(pair,a,work)
        if not decision["written"]:
            result["pending"].append("staging check did not pass")
            return result
        post,parts2,_ = analyze(read(work))
        _,audit,_ = decide(post,parts2,a)
        holds = release_holds(post,audit,answer,trusted_schematic=trusted_schematic,changes=findings)
        result["pending"].extend(holds)
        if not holds and not destination.exists() and not destination.is_symlink():
            work.rename(destination)
            result["copied"] = True
    return result


if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__,allow_abbrev=False)
    p.add_argument("schematic",type=Path)
    p.add_argument("pcb",type=Path)
    p.add_argument("--receipt",type=Path,help="local field09 inference receipt for this pair")
    p.add_argument("--copy",type=Path,help="new directory for a verified review copy")
    p.add_argument("--trust-schematic",action="store_true",help="confirmed independent source authority")
    args = p.parse_args()
    pair = {"sch":args.schematic.read_bytes(),"brd":args.pcb.read_bytes()}
    ticket = json.loads(args.receipt.read_bytes(),object_pairs_hook=sol.api._unique) if args.receipt else None
    print(dump(review(pair,ticket,args.copy,args.trust_schematic)))
