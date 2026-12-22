"""List feasible options for human review. Keep ambiguity and lockouts read-only."""
from pathlib import Path
import argparse
from copy import deepcopy
from analog_net import parse, pack, evaluate, passing, plan, transact, verify_edit, need
from project_trial import specs
from eagle_copy import repair, read_pair, mapping, project


def options(case):
    initial = evaluate(case)
    reason,proposal = plan(case)
    candidates = []
    if not passing(initial):
        for ref,values in case["allow"].items():
            for value in sorted(set(values)):
                alternate = deepcopy(case)
                alternate["parts"][ref]["value"] = value
                checks = evaluate(alternate)
                if passing(checks):
                    verify_edit(case,alternate,(ref,value))
                    candidates.append(dict(ref=ref,value=value,checks=checks))
    need((len(candidates)==1)==bool(proposal),"proposal mismatch")
    return dict(initial=initial,action=reason,options=candidates)


def board_review(folder,index,ref,dest=None):
    # Only use the registered fixture for the named design. No arbitrary third-party board edits.
    from eagle_copy import REGISTRY, patch
    from hashlib import sha256
    need(0<=index<len(REGISTRY),"board index")
    spec, = [x for x in specs()[index] if ref in x["refs"]]
    raw = read_pair(folder)
    case,label,count = project(raw,spec,ref)
    need(label in spec["stock"][ref],"unregistered label")
    result = dict(contacts=count,review=options(case))
    if dest is not None:
        # Prove the entire project matches this pinned design modulo the selected value.
        valid = False
        for value in spec["stock"][ref]:
            pair = raw if value==label else patch(raw,ref,label,value)
            if {k:sha256(v).hexdigest() for k,v in pair.items()}==REGISTRY[index]["files"]:
                valid = True
                break
        need(valid,"board drift outside target")
        result["transaction"] = repair(raw,spec,ref,dest)
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input",type=Path)
    parser.add_argument("--board",type=int)
    parser.add_argument("--ref")
    parser.add_argument("--repair-copy",type=Path)
    args = parser.parse_args()
    if args.board is not None:
        result = board_review(args.input,args.board,args.ref,args.repair_copy)
    else:
        result = options(parse(args.input.read_bytes()))
        if args.repair_copy:
            result["transaction"] = transact(args.input,args.repair_copy)
    print(pack(result).decode())
