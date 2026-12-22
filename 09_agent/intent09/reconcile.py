"""Production policy following the sealed trial. A full consistent assignment may resolve ties."""
from cosim import refs,parse_pair,serial
from intent import apply,analyze as first,repair as original,persist,inventory_delta,library


def analyze(data,cards,inventory=None):
    result=first(data,cards,inventory)
    issues=result["findings"]
    if inventory is None or not issues or all(issues.values()) or any(not k.startswith("common:") for k in issues):
        return result
    # Require independent library evidence for every site. Never infer a permutation by order.
    doc=parse_pair(data)
    info=refs(doc)
    assignment={}
    for site,action in issues.items():
        r=site.split(":",1)[1]
        label=library(info[r])
        if not label or (action and action[2]!=label):
            return result
        assignment[site]=("both",r,label)
    apply(doc,assignment)
    if list(inventory_delta(refs(doc),inventory)) or first(serial(doc),cards,inventory)["findings"]:
        return result
    return dict(result,findings=assignment,reconciled=True)


def repair(data,dest,cards,inventory=None):
    result=analyze(data,cards,inventory)
    if not result.get("reconciled"):
        return original(data,dest,cards,inventory)
    doc=parse_pair(data)
    apply(doc,result["findings"])
    persist(dest,serial(doc),lambda saved:not first(saved,cards,inventory)["findings"])
    return dict(result,written=True,residual=[])
