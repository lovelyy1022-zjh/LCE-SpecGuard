"""Evaluate concrete second-review claims against an independent current editor snapshot."""
from arb_gate import tagged,terminals,own
from rescan_run import parts,diagnose
from rescan_solver import designation,nominal,mismatch


def examine(state,kind,ref,pin=None):
    """No injected value, historic design or previous acceptance flag is an input."""
    answer=dict(kind=kind,decision="unknown",reason="incomplete")
    def conclude(hit,basis):
        return dict(kind=kind,decision="supported" if hit else "refuted",reason=basis)
    try:
        sch=[r for r in state["sch"]["components"] if r["designator"]==ref]
        pcb=[r for r in state["pcb"]["components"] if r["designator"]==ref]
        if kind=="missing":
            if not sch and not pcb:
                clue=diagnose(state)["missing"]
                if clue["review"] and clue["hints"]==[ref]:
                    return conclude(True,"both absent and geometrical gap")
                return dict(answer,reason="no exact reference")
            if len(sch)==len(pcb)==1:
                terminals(state,ref)
                return conclude(False,"linked device, pins and pads")
        elif len(sch)==len(pcb)==1:
            body=pcb[0]
            attr=tagged(state["attrs"],ref)
            if not attr["uniqueId"] or attr["uniqueId"]!=sch[0]["uniqueId"]:
                return answer
            if kind=="open":
                if pin is None:
                    return answer
                leads=[p for p in state["sch"]["netlist"]["rows"] if
                       p["designator"]==ref and str(p["pinNumber"])==pin]
                pads=[p for p in own(state["pcb"],body) if str(p["padNumber"])==pin]
                if len(pads)==len(leads)==1 and leads[0]["net"]:
                    wiring=leads[0]["net"]
                    if pads[0]["net"] in ("",wiring):
                        return conclude(not pads[0]["net"],"schematic pin vs pad network")
            elif kind=="value":
                part,=[p for p in parts(state) if p["ref"]==ref]
                if mismatch(part):
                    return conclude(True,"two values vs part number and labels")
                spec=designation(part["part"],ref[0])
                if spec is not None and nominal(part["land"],ref[0])==spec==nominal(
                        part["symbol"],ref[0]):
                    return conclude(False,"two values match part number")
    except (KeyError,ValueError,TypeError,IndexError,AttributeError):
        pass
    return answer


def objections(state,initial):
    """Reissue the same site-specific objections after each persisted step."""
    claims=[examine(state,"value",r["ref"]) for r in initial["wrong"]]
    claims.extend(examine(state,"open",r["ref"],r["pin"]) for r in initial["opens"])
    hints=initial["missing"]["hints"]
    if len(hints)==1:
        claims.append(examine(state,"missing",hints[0]))
    elif initial["missing"]["review"]:
        claims.append(dict(kind="missing",decision="unknown",reason="no exact reference"))
    return claims
