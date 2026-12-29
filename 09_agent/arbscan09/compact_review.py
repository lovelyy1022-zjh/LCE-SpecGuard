"""Bound the reviewer to actual identifiers. Never repair a bad response with a clean default."""
import argparse
import json
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent/"independent09"))
import trial_flow as previous
from trial_inputs import check,obj,save,sha,digest
from publish_local_review import local,MODEL,DIGEST
import chain

OPTIONS=dict(seed=290912,temperature=0,num_ctx=8192,num_predict=128)


def choices(body):
    result={}
    for i,(ref,sch,brd,device,pkg,*pins) in enumerate(body["passives"],1):
        for kind,prefix in (("value","V"),("common","C")):
            result[prefix+str(i)]=dict(kind=kind,ref=ref,pad="")
        if len(pins)==1 and pins[0] and isinstance(pins[0][0],list):
            pins=pins[0]
        for j,(pad,net,actual) in enumerate(pins,1):
            if actual!=[net]:
                result[f"O{i}.{j}"]=dict(kind="open",ref=ref,pad=pad)
    for j,span in enumerate(body["spans"],1):
        result["L"+str(j)]=dict(kind="lost",ref=span[0],pad="")
    return result


def project(raw):
    sample=json.loads(raw)
    sysmsg,data=sample["messages"]
    check(sysmsg["content"]==chain.AUDIT and sample["response_format"]["json_schema"]["schema"]==chain.FORMAT,
          "unexpected input contract")
    body=json.loads(data["content"])
    mapping=choices(body)
    ids=list(mapping) or ["NA"]
    schema=dict(type="object",properties=dict(
        uncertain=dict(type="boolean"),
        ids=dict(type="array",items=dict(type="string",enum=ids),maxItems=min(8,len(ids)))),
        additionalProperties=False,required=["uncertain","ids"])
    guide=sysmsg["content"].partition("For lost give")[0]+"""
Use only the listed IDs. Vn = mismatch of markings at passive row n,
Cn = independently wrong shared value at row n, On.j = broken contact j at row n,
Lj = physical missing component at span j. Row numbers start at 1.
Return unique IDs of credible faults only, [] for none. Set uncertain for unresolved safety
concerns or overflow. Never invent a location or repeat an ID."""
    body["passives"]=[[i]+row for i,row in enumerate(body["passives"],1)]
    body["options"]=list(mapping)
    messages=[dict(role="system",content=guide),dict(role="user",content=chain.dump(body))]
    return chain.sol.body(dict(messages=messages,format=schema)),mapping


def decode(mapping,result):
    if not isinstance(result,dict) or set(result)!={"uncertain","ids"} or type(result["uncertain"])!=bool:
        return
    ids=result["ids"]
    if (type(ids)!=list or len(ids)>8 or any(type(k)!=str or k not in mapping for k in ids)
            or len(set(ids))!=len(ids)):
        return
    answer=dict(uncertain=result["uncertain"],alerts=[mapping[k] for k in ids])
    if chain.valid(answer):
        return answer


def local_vote(raw,folder,send=False):
    compact,mapping=project(raw)
    tag=sha(compact)
    path=folder/(tag+".json")
    spec=json.loads(compact)
    payload=dict(model=MODEL,stream=False,think=False,messages=spec["messages"],
                 format=spec["response_format"]["json_schema"]["schema"],options=OPTIONS)
    if not path.exists():
        check(send,"missing offline review")
        save(path,dict(tag=tag,query=payload,response=local("/api/chat",payload)))
    item=obj(path)
    check(item["tag"]==tag and item["query"]==payload,"review drift")
    reply=item["response"]
    check(reply["done"] and reply["model"]==MODEL,"incomplete")
    valid=0<reply["prompt_eval_count"]<OPTIONS["num_ctx"]-OPTIONS["num_predict"]
    result=None
    if reply.get("done_reason")=="stop" and valid:
        try:
            result=json.loads(reply["message"]["content"],object_pairs_hook=previous.sol.api._unique)
        except (TypeError,ValueError):
            pass
    return dict(answer=decode(mapping,result),prompt=reply["prompt_eval_count"],output=reply["eval_count"],
                stop=reply["done_reason"],context=valid,tag=tag)


def collect(records,folder,send):
    folder.mkdir(parents=True,exist_ok=True)
    lock=dict(model=MODEL,digest=DIGEST,options=OPTIONS,code=digest(Path(__file__)),
              requests={t:sha(x["raw"]) for t,x in records.items()})
    path=folder/"contract.json"
    if not path.exists():
        check(send,"missing contract")
        save(path,lock)
    check(obj(path)==lock,"contract changed")
    if send:
        check(any(x["name"]==MODEL and x["digest"]==DIGEST for x in local("/api/tags")["models"]),"model digest")
    votes={}
    for i,(t,x) in enumerate(sorted(records.items()),1):
        votes[t]=local_vote(x["raw"],folder,send)
        if send:
            print(i,len(records),votes[t]["stop"],votes[t]["answer"] is not None,flush=True)
    return votes


def archive(root):
    previous.confirm(root)
    records=previous.catalog(root,"review")
    lock=obj(root/"local-audit"/"profile.json")
    check(len(records)==36 and {t:sha(v["raw"]) for t,v in records.items()}==lock["requests"],"archive changed")
    return records


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    records=archive(args.archive)
    for x in records.values():
        project(x["raw"])
    collect(records,args.output,True)
