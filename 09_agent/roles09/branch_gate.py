"""File-pair transactions. No clean design, injection plan or LLM in this module."""
from copy import deepcopy
from xml.etree import ElementTree as ET
from role_inputs import read
from attest import check_pair
from field_repair import apply_edits
from eagle_spice import serial
from geo_rebuild import insert


def snapshot(path, data):
    path.mkdir()
    for ext in ("sch","brd"):
        with (path/("board."+ext)).open("xb") as out:
            out.write(data[ext])
    saved=read(path)
    if saved!=data:
        raise ValueError("persistence mismatch")
    return saved


def evidence(action, proof):
    """Electrical entitlement, additional to structural checks on the written pair."""
    kind=action.split(":")[0]
    if kind in ("value","open"):
        return "" if proof.get("direct") else "no direct cross-domain proof"
    if not proof.get("complete"):
        return "incomplete electrical check"
    if not proof.get("feasible"):
        return "candidate fails electrical test"
    if proof.get("fixed"):
        return ""
    if proof.get("conflict"):
        return "ambiguous operating role"
    if kind=="common":
        if proof.get("hardCorrection") or proof.get("outlier"):
            return ""
        return "installed marking not independently disproved"
    if kind=="lost":
        if proof.get("paired") or proof.get("function") or proof.get("consensus"):
            return ""
        return "unresolved rating"
    return "unknown action"


def assemble(doc,changes,slot):
    # A joint copy preserves the association of proposed pins with exact segments.
    tree,addition=deepcopy((doc,slot))
    apply_edits(tree,changes)
    if addition:
        insert(tree,addition)
    return serial(tree)


def apply_batch(data,doc,actions,slot,proofs,folder):
    """Commit verified deltas to a private preview only. Roll back to the last prefix."""
    keep={}
    added=None
    rows=[]
    state=data
    pending=dict(actions)
    if slot:
        pending["lost:"+slot["ref"]]=slot["value"]
    if not pending:
        return state,rows,[],None
    folder.mkdir()
    order={"open":0,"value":1,"common":2,"lost":3}
    for i,key in enumerate(sorted(pending,key=lambda k:(order[k.split(":")[0]],k))):
        is_new=key.startswith("lost:")
        now=slot if is_new else None
        trial={**keep,**({} if is_new else {key:pending[key]})}
        path=folder/str(i)
        before=state
        try:
            attempted=assemble(doc,trial,now)
            saved=snapshot(path,attempted)
            verify=check_pair(before,saved,{} if is_new else {key:pending[key]},
                              now["ref"] if now else None)
            reason="" if verify["ok"] else "independent XML veto"
            if not reason:
                reason=evidence(key,proofs.get(key,{}))
        except (AttributeError,ValueError,TypeError,LookupError,ArithmeticError,StopIteration,ET.ParseError):
            reason="invalid local operation"
        if reason:
            # Kept prefix is reconstructed from the damaged input, excluding only this delta.
            undo=assemble(doc,keep,None) if keep else data
            state=snapshot(folder/("rollback-"+str(i)),undo)
            if state!=before:
                raise ValueError("partial rollback drift")
        else:
            state=saved
            keep=trial
            added=now
        rows.append(dict(site=key,ok=not reason,reason=reason,rolledBack=bool(reason)))
    accepted=[r["site"] for r in rows if r["ok"]]
    check=check_pair(data,state,keep,added["ref"] if added else None)
    if not check["ok"]:
        raise ValueError("composed preview changed unrelated content")
    if accepted:
        snapshot(folder/"retained",state)
    return state,rows,accepted,check


def withdraw(doc,data,actions,slot,checks,refs,folder):
    """If a late operating check fails, remove only affected actions; never promote a partial."""
    kept={}
    addition=None
    for c in checks:
        key=c["site"]
        if not c["ok"]:
            continue
        ref=key.split(":")[1].split(".")[0]
        if ref in refs:
            c.update(ok=False,reason="late branch veto",rolledBack=True)
        elif key.startswith("lost:"):
            addition=slot
        else:
            kept[key]=actions[key]
    revised=assemble(doc,kept,addition) if kept or addition else data
    pair=snapshot(folder,revised)
    if not check_pair(data,pair,kept,addition["ref"] if addition else None)["ok"]:
        raise ValueError("late rollback changed unrelated objects")
    return [r["site"] for r in checks if r["ok"]]
