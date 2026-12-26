"""Interactive entry for one local scenario. Model opinions never replace graph evidence."""
import argparse
import json
from pathlib import Path
from logic_graph import HERE, audit, read, require, documents, identify, BME, TIMER, TP
from trial_graph import MODELS, check, question, api
from scale import decode, FIELDS, wire
from answer_scale import state_for


def review_case(case, model=None, targets=None):
    b,c = case["board"],case["scenario"]
    ref,t = c["ref"],c["task"]
    result = audit(b,c["samples"],targets)
    row = result["states"].get(ref)
    require(row and row["task"]==t,"scenario target mismatch")
    if model:
        suggestion = dict(model=model,state="unknown",agrees=None)
        result["advisory"] = suggestion
        if row["state"]=="unknown":
            suggestion["reason"] = "unverified graph"
            return result
        try:
            # Reject free-form text and unrelated active circuits on the local probe path.
            for part in b["components"]:
                wire(part["designator"])
                for p in part["pins"]:
                    if p["net"]:
                        wire(p["net"])
            require(len(result["states"])==3 and
                    {item["task"] for item in result["states"].values()}==set(FIELDS),
                    "probe scope")
            req = question(b,c)
            require(len(req["messages"][0]["content"])<1000,"probe budget")
            check(model)
            reply = decode(model,req,api("chat",dict(model=model,**req)))
            if reply:
                state = state_for(t, reply["answer"])
                suggestion.update(state=state,agrees=None if state=="unknown" else row["state"]==state)
            else:
                suggestion["reason"] = "invalid response"
        except Exception as exc:
            suggestion["reason"] = type(exc).__name__
    return result


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case",type=Path)
    parser.add_argument("--targets",type=Path)
    parser.add_argument("--docs",type=Path)
    parser.add_argument("--model",choices=list(MODELS))
    args = parser.parse_args()
    if args.docs:
        documents(args.docs)
    result = review_case(read(args.case),args.model,read(args.targets) if args.targets else None)
    print(json.dumps(result,ensure_ascii=False,indent=2))
