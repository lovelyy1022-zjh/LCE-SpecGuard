"""Separate alerts from estimates. Use the unmodified 45793e6 decoder as one witness."""
import release_inputs
import one_proof as op
import device_limits as dl
import masked_residual as masked
import view_order
import selective
from cycle import ref
from single_inputs import analyze

WEAK = {"extreme masked discrepancy", "small polarized capacitor needs review"}


def triage(scan, backed):
    # Never discard a second, independently supported allegation at the same site.
    keep, advisory = [], []
    for a in scan["alerts"]:
        if a["reason"] in WEAK and a["site"] not in backed:
            advisory.append(a["site"])
        else:
            keep.append(a)
    reduced = dict(scan, alerts=keep)
    return reduced, sorted(set(advisory))


def recalibrate(a, upstream):
    """Same proposal and eligibility denominator as A. Only soft estimates can move."""
    plan = a["plan"]
    base = upstream["plan"]
    independent = set(base["claims"]) | {s for s in plan["edits"] if s.startswith("common:")}
    independent.update(selective.panel.alarms(upstream["finalScan"]))
    for k in ("scan","finalScan"):
        independent.update(t["site"] for t in a[k]["alerts"] if t["reason"] not in WEAK)
    _, low = triage(a["scan"], independent)
    final, weak = triage(a["finalScan"], independent)
    notes = set(low+weak)
    remove = WEAK - set(selective.panel.blockers(final))
    reasons = set(plan["barriers"])-remove
    revised = dict(plan, claims=sorted(set(plan["claims"])-notes), barriers=sorted(reasons))
    return dict(a, plan=revised, suggestions=sorted(notes))


def selection(state):
    """Read only the explicit device-option code, never a value or a description."""
    ctx = op.base._parse(state["sch"], state["brd"])
    picks = {}
    for r, p in ctx[1].items():
        if not dl.joined(p) or dl.wires(p) & ctx[3]:
            continue
        try:
            nodes = op.base._identity(ctx[2], r, p, ctx[4])
            kind = p["kind"]
            case = view_order.package(kind,p["pkg"],"")
            if not case or not op._lands(ctx[4],ctx[2],nodes[1],case):
                continue
            marks = view_order.selector(nodes[0],kind,case)
            if len(marks)==1:
                picks[r] = next(iter(marks))
        except (LookupError,ValueError,TypeError,ArithmeticError,AttributeError,StopIteration):
            continue
    return picks


def qualification(ctx, r, card, proof, bindings, devices):
    if proof.get("block") or (proof["unique"] and proof["q"]!=card["q"]):
        return "contradictory device specification"
    if card["checkPolarity"]:
        return "polarity and derating need verification"
    if not card["manufacturerPresent"] and not card.get("peerSelector"):
        return "manufacturer not confirmed"
    # Check applicability to the physical branch independently from order syntax.
    try:
        _, veto = op._operating(ctx,r,card["q"],bindings,devices)
    except (LookupError,ValueError,TypeError,ArithmeticError,AttributeError,StopIteration):
        return "incomplete operating data"
    if veto:
        return "incompatible operating range"
    part = ctx[1][r]
    rails = [dl.power(n) for n in dl.wires(part)]
    if card["ratedV"] and any(v and v>=card["ratedV"] for v in rails):
        return "voltage margin"
    return ""


def peer_orders(ctx):
    """Each target is masked in turn. A shared part number alone is insufficient."""
    import re
    from collections import defaultdict
    cohorts=defaultdict(list)
    for r,p in ctx[1].items():
        if (not dl.joined(p) or dl.wires(p) & ctx[3] or re.fullmatch(r"[RC]9[0-9]{4}",r)
                or set(p["pads"]) & {"+","-"}):
            continue
        try:
            nodes=op.base._identity(ctx[2],r,p,ctx[4])
            codes=[{op._code(x) for x in op.base._attribute(n,op._CODE)} for n in nodes]
            makers=[{op._maker(x) for x in op.base._attribute(n,op._MAKER)} for n in nodes]
            if len(set.union(*codes))!=1 or len(set.union(*makers))>1:
                continue
            if not any(codes[:2]):
                continue
            code=next(iter(set.union(*codes)))
            if (not re.fullmatch(r"[A-Z0-9][A-Z0-9./-]{7,40}",code)
                    or not re.search(r"[A-Z]",code) or not re.search(r"[0-9]",code)):
                continue
            maker=next(iter(set.union(*makers)),None)
            case=op._case(p["kind"],p["pkg"])
            if not case or not op._lands(ctx[4],ctx[2],nodes[1],case):
                continue
            marks=view_order.selector(nodes[0],p["kind"],case)
            vendor=any(c and m for c,m in zip(codes[:2],makers[:2]))
            family=nodes[0].get("deviceset","").upper()
            if any(t in family for t in ("TANT","POLAR","ELECTROLYT")):
                continue
            cohorts[p["kind"],case,maker,code].append((r,marks,vendor))
        except (LookupError,ValueError,TypeError,ArithmeticError,AttributeError,StopIteration):
            continue
    found={}
    for (kind,case,maker,code),group in cohorts.items():
        if len(group)<3:
            continue
        for r,marks,vendor in group:
            peers=[ctx[1][other] for other,_,_ in group if other!=r]
            alternatives={dl.value(p) for p in peers}
            if len(alternatives)!=1 or len({frozenset(dl.wires(p)) for p in peers})<2:
                continue
            q=next(iter(alternatives))
            if not q or marks-{q}:
                continue
            # Strictly require a manufacturer plus three controls, or an independently
            # parseable device option plus two controls. Never use the evaluated value.
            if not (vendor and len(peers)>=3 or marks=={q}):
                continue
            decoded=op._decode(kind,maker,code) if maker else None
            if decoded and (decoded[1]!=case or decoded[2]!=q):
                continue
            p=ctx[1][r]
            observed=dl.value(p)
            if observed is None or not all((t:=dl.rated(p[s],kind)) and t[1] is None
                                           for s in ("sch","pcb")):
                continue
            found[r]=dict(q=q,case=case,manufacturerPresent=vendor,peerSelector=marks=={q},
                          controls=len(peers),checkPolarity=False,ratedV=None,
                          discrepancy=q!=observed,series="repeated order")
    return found


def establish(state, prior, ops):
    proof = selective.prove(state,prior,ops)
    cards = view_order.inspect(state)
    excluded = {ref(s) for s in ops if s.startswith("lost:")}
    ctx = op.base._parse(state["sch"],state["brd"])
    for r,peer in peer_orders(ctx).items():
        if r not in cards:
            cards[r]=peer
        elif peer["q"]!=cards[r]["q"]:
            proof[r]=dict(proof[r],block=True,conflict=False,unique=False,q=None,
                          reason="incompatible specifications")
    if not cards:
        return proof, {}
    devices = op._devices(ctx)
    evidence = {}
    bindings = {r:dict(q=c["q"]) for r,c in cards.items() if r not in excluded}
    for r,c in sorted(cards.items()):
        if r in excluded or r not in proof:
            continue
        stop = qualification(ctx,r,c,proof[r],bindings,devices)
        evidence[r] = dict(c, clearance=not stop, hold=stop)
        if not stop:
            proof[r] = dict(q=c["q"], unique=True, conflict=c["discrepancy"], single=True,
                            evidence=["instance order","physical lands",c["series"]],
                            reason="ordered nominal", block=False)
    return proof,evidence


def assess(before,state,ops,proof,cards,wide,claims):
    raw = masked.evaluate(before,state,ops,proof,wide)
    explicit = selection(state)
    parts = analyze(state)[1]
    added = {ref(s) for s in ops if s.startswith("lost:")}
    extra = {"common:"+r for r,c in cards.items() if c["discrepancy"]}
    extra |= {"common:"+r for r,q in explicit.items() if r not in added
              and (actual:=dl.value(parts[r])) is not None and actual!=q}
    # The selector alone is a discrepancy to resolve, not permission to rewrite.
    hard, suggestions = triage(raw, set(claims)|extra)
    return hard, suggestions, extra
