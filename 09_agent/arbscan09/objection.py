"""Resolve individual objections only with electrical evidence in the reopened pair."""
from batch_inputs import analyze
from cycle import ref
from reaudit import verify_delta
from evidence import part_evidence as evidence
import device_panel as panel
import device_limits as dl
import joint_release as joint
import chain
import cf_audit

GAP={"unresolved numbering gap","number gap with free trace and drawing"}


def rank(inventory):
    # Drawing ends elsewhere on a board do not locate this particular component.
    return {s for s in inventory["alerts"] if s.startswith("lost:")
            and set(inventory["reasons"][s])<=GAP}


def adjudicate_site(site,parts,proofs,orders,independent):
    kind,_,loc=site.partition(":")
    r,_,pin=loc.partition(".")
    p=parts.get(r)
    if not p or p["ambiguous"] or not dl.joined(p) or site in independent:
        return False,"unresolved topology or independent alarm"
    if kind=="open":
        row=p["pads"].get(pin)
        if row and row[0] and row[1]==[row[0]]:
            return True,"exact pad on expected net"
    if kind=="value" and dl.value(p) is not None:
        return True,"equal parsed markings and connected pair"
    if kind=="common":
        proof=proofs.get(r)
        if proof and (proof.get("conflict") or proof.get("block")):
            return False,"inconsistent order evidence"
        if panel.certified(proof,p) or (r in orders and orders[r]["selected"] and orders[r]["q"]==dl.value(p)):
            return True,"independent nominal agrees"
    return False,"requires independent evidence"


def resolve(before,after,branch,reply,inventory):
    plan=branch["plan"]
    denied=set(plan["barriers"])
    if not plan["proposal"] or denied:
        return False,sorted(denied),[]
    if not chain.valid(reply) or type(reply.get("uncertain"))!=bool:
        return False,["missing or invalid review"],[]
    edits=plan["edits"]
    parts=analyze(after)[1]
    _,board=chain.inspection(after)
    local=set(board["local"])
    notes=[]
    # No permission to clear an independent scanner alarm from the model alone.
    gaps=rank(inventory)-local
    hard=(set(inventory["alerts"])-gaps)|local
    orders=evidence.inspect(after)
    hard.update("common:"+r for r,v in orders.items() if v["q"]!=v["observed"])
    if board["unsafe"] or board["uncertainSlot"] or not parts:
        denied.add("unsafe mapping or geometry")
    if hard:
        denied.add("independent residual")
    if not edits or verify_delta(before,after,edits) or not joint.verified(before,after,edits):
        denied.add("transaction not reversible")
    if cf_audit.inspect(before,after)["veto"]:
        denied.add("counterfactual veto")
    for s in sorted(gaps):
        notes.append(dict(site=s,cleared=True,reason="unbound numbering gap only"))
    for s in sorted(chain.model_sites(reply)|hard):
        cleared,why=adjudicate_site(s,parts,branch["proofs"],orders,hard)
        notes.append(dict(site=s,cleared=cleared,reason=why))
        if not cleared:
            denied.add("unresolved electrical objection")
    checks=joint.check_items(before,after,edits,branch["proofs"])
    by_site={x["site"]:x["ok"] for x in checks}
    for site in edits:
        if branch.get("purchase")==site:
            r=ref(site)
            q=evidence.recover(before).get(r)
            if (not q or not evidence.verify(after,r,q) or not branch.get("operating")
                    or not orders.get(r,{}).get("selected")):
                denied.add("purchase failed revalidation")
        elif not by_site.get(site):
            denied.add("component acceptance failed")
    if reply["uncertain"]:
        # No blanket conversion of abstentions into permission.
        if (not all(s.startswith(("open:","value:")) for s in edits) or
                not branch["rebuilt"] or inventory["assessed"]!=inventory["passives"] or gaps):
            denied.add("insufficient coverage for abstention")
    return not denied,sorted(denied),notes
