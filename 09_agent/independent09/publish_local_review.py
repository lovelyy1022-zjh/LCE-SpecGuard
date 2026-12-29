"""Supplementary paired protocol after review quota rejection. No paid calls or imitated receipts."""
import argparse
import http.client
import json
from pathlib import Path

from trial_inputs import check,check_inputs,obj,save,sha,digest
import trial_flow as flow
import trial_run
import chain

MODEL="qwen3:4b"
DIGEST="359d7dd4bcdab3d86b87d73ac27966f4dbb9f5efdfcc75d34a8764a09474fae7"
OPTIONS=dict(seed=290912,temperature=0,num_ctx=8192,num_predict=512)


def local(path,data=None):
    connection=http.client.HTTPConnection("127.0.0.1",11439,timeout=300)
    try:
        payload=json.dumps(data,ensure_ascii=False).encode() if data else None
        connection.request("POST" if payload else "GET",path,payload,{"Content-Type":"application/json"})
        response=connection.getresponse()
        check(response.status==200,"local server error")
        return json.loads(response.read(1500000))
    finally:
        connection.close()


def payload(raw):
    sample=json.loads(raw)
    schema=sample["response_format"]["json_schema"]["schema"]
    check(schema==chain.FORMAT and sample["messages"][0]["content"]==chain.AUDIT,"review protocol")
    return dict(model=MODEL,stream=False,messages=sample["messages"],format=schema,
                think=False,options=OPTIONS)


def validated(reply):
    check(reply["done"] and reply["model"]==MODEL,"wrong model or incomplete call")
    check(0<reply["prompt_eval_count"]<OPTIONS["num_ctx"]-OPTIONS["num_predict"],"context overflow")
    if reply.get("done_reason")!="stop":
        return None
    try:
        answer=json.loads(reply["message"]["content"],object_pairs_hook=flow.sol.api._unique)
        if (isinstance(answer,dict) and set(answer)=={"uncertain","alerts"}
                and type(answer["uncertain"]) is bool and chain.valid(answer)
                and all(set(x)=={"kind","ref","pad"} for x in answer["alerts"])):
            return answer
    except (KeyError,ValueError,TypeError,AttributeError):
        pass
    return None


def stage(root):
    check_inputs(root)
    flow.stamp(root)
    records=flow.catalog(root,"review")
    paid=root/"review-receipts"
    check(not list(paid.glob("*.json")),"do not mix review models")
    attempts={p.stem:p.read_text("ascii") for p in paid.glob("*.started")}
    check(not attempts or attempts=={k:sha(e["raw"]) for k,e in records.items()},"incomplete attempt log")
    profile=dict(model=MODEL,digest=DIGEST,options=OPTIONS,think=False,
                 abortedPaidAttempts=len(attempts),unique=len(records),
                 logical=sum(len(x["keys"]) for x in records.values()),
                 candidates=sha((root/"prepared.json").read_bytes()),
                 reviewCode=digest(Path(__file__)),requests={k:sha(v["raw"]) for k,v in records.items()})
    return profile,records


def run(root):
    profile,records=stage(root)
    dest=root/"local-audit"
    dest.mkdir(exist_ok=True)
    if not (dest/"profile.json").exists():
        save(dest/"profile.json",profile)
    check(obj(dest/"profile.json")==profile,"local audit drift")
    check(any(r["name"]==MODEL and r["digest"]==DIGEST for r in local("/api/tags")["models"]),
          "expected locally installed qwen3:4b")
    for i,(token,entry) in enumerate(sorted(records.items()),1):
        path=dest/(token+".json")
        query=payload(entry["raw"])
        if not path.exists():
            reply=local("/api/chat",query)
            validated(reply)
            save(path,dict(hash=sha(entry["raw"]),reply=reply))
        row=obj(path)
        check(row["hash"]==sha(entry["raw"]),"audit projection changed")
        validated(row["reply"])
        if i%4==0 or i==1 or i==len(records):
            print("local",i,"of",len(records),flush=True)


def answers(root):
    profile,records=stage(root)
    dest=root/"local-audit"
    check(obj(dest/"profile.json")==profile,"local protocol drift")
    check({p.stem for p in dest.glob("*.json")}==set(records)|{"profile"},"missing local result")
    jobs={k:{} for k in check_inputs(root)["jobs"]}
    ledger={}
    for token,entry in sorted(records.items()):
        file=dest/(token+".json")
        row=obj(file)
        check(row["hash"]==sha(entry["raw"]),"changed local question")
        reply=row["reply"]
        answer=validated(reply)
        for k,name in entry["keys"]:
            jobs[k][name]=dict(answer=answer)
        ledger[token]=dict(responseSHA256=sha(file.read_bytes()),input=reply["prompt_eval_count"],
                           output=reply["eval_count"],valid=answer is not None,
                           cases=sorted(k for k,_ in entry["keys"]))
    return jobs,dict(profile,receipts=ledger)


def finish(root):
    jobs,manifest=answers(root)
    trial_run.finish(root,jobs)
    check(flow.prepared(root)==obj(root/"prepared.json"),"proposal drift")
    lock=root/"loop-verdicts"/"local-audit.json"
    if not lock.exists():
        save(lock,manifest)
    check(obj(lock)==answers(root)[1],"local audit drift")
    save(root/"locked.json",dict(code=flow.stamp(root),cases=flow.state(root),
         base=sha((root/"prepared.json").read_bytes())))
    flow.confirm(root)
    print("sealed",sha((root/"locked.json").read_bytes()))


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase",choices=("run","finish"))
    cli.add_argument("root",type=Path)
    args=cli.parse_args()
    (run if args.phase=="run" else finish)(args.root)
