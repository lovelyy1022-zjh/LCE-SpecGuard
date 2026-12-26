"""Joint diagnosis and repair. Only a damaged file pair and its own masked responses enter."""
from itertools import product
import re
from math import prod
from scan_inputs import analyze
import role_engine as old
import remnant
import crosscheck
import branch_gate as gate
from geo_rebuild import quantity
from nominal_engine import marked, resolve
from lce_specguard.field_constraints import verify_constraints


def pin_center(owner, pin):
    import math
    rotation = owner.get("rot", "R0")
    if not re.fullmatch("M?R(?:0|90|180|270)", rotation):
        raise ValueError("unverified pin rotation")
    x,y = (float(pin.attrib[k]) for k in "xy")
    for _ in range(int(rotation.split("R")[1]) // 90):
        x,y = -y,x
    point = (float(owner.attrib["x"])+(-x if rotation.startswith("M") else x),
             float(owner.attrib["y"])+y)
    if not all(math.isfinite(v) for v in point):
        raise ValueError("unverified coordinates")
    return point


def direct_contact(doc, segment, added, owner, pin):
    """Wireless point-to-point contact needs a second, independently resolved pin."""
    from attest import one, named, library, need
    from math import dist
    need(not segment.findall("wire") and len(segment.findall("pinref"))==2, "not a direct pin pair")
    other = one(v for v in segment.findall("pinref") if v.get("part") != added)
    sch = doc["sch"].find("drawing/schematic")
    part = named(sch,"parts/part",other.attrib["part"])
    inst = one(i for i in sch.findall("sheets/sheet/instances/instance")
               if i.get("part")==other.get("part") and i.get("gate")==other.get("gate"))
    lib = library(sch,part)
    ds = named(lib,"devicesets/deviceset",part.attrib["deviceset"])
    symbol = named(ds,"gates/gate",other.attrib["gate"]).attrib["symbol"]
    target = named(named(lib,"symbols/symbol",symbol),"pin",other.attrib["pin"])
    need(dist(pin_center(inst,target),pin_center(owner,pin)) <= .00021,"direct pin mismatch")


def check_pair(before, after, edits, added):
    """Independent inverse check for an EAGLE pin directly on a supply symbol."""
    import attest as a
    normal = a.check_pair(before,after,edits,added)
    if not added or normal["ok"] or normal["reason"]!="rebuild off wire endpoint":
        return normal
    try:
        doc = a.parse(after)
        p,e,inst,logical,contacts,pins,pads = a.site(doc,added)
        a.leaf(p,"name library library_urn deviceset device value")
        a.leaf(e,"name library library_urn package value x y rot")
        a.leaf(inst,"part gate x y rot")
        for _, seg, edge in logical:
            pin = a.one(t for t in pins if t.get("name")==edge.get("pin"))
            a.leaf(edge,"part gate pin")
            if seg.findall("wire"):
                a.on_end(inst,pin,seg)
            else:
                direct_contact(doc,seg,added,inst,pin)
            seg.remove(edge)
        for net,edge in contacts:
            a.leaf(edge,"element pad")
            pad = a.one(t for t in pads if t.get("name")==edge.get("pad"))
            a.need(pad.tag=="smd" and pad.get("layer")=="1","unsupported pad")
            a.on_end(e,pad,net,"16" if "M" in e.get("rot","") else "1")
            net.remove(edge)
        doc["sch"].find("drawing/schematic/parts").remove(p)
        a.one(doc["sch"].findall("drawing/schematic/sheets/sheet/instances")).remove(inst)
        doc["brd"].find("drawing/board/elements").remove(e)
        from xml.etree import ElementTree as ET
        stripped = {k:ET.tostring(v,encoding="utf-8") for k,v in doc.items()}
        proof=a.check_pair(before,stripped,edits,None)
        if proof["ok"]:
            return dict(ok=True,reason="",directPin=True)
    except (ValueError,LookupError,TypeError,ArithmeticError,AttributeError,StopIteration):
        pass
    return normal


def transact(data,doc,actions,added,proofs,folder):
    """Make direct edits first. Verify the optional added part both locally and globally."""
    state,checks,retained,proof=gate.apply_batch(data,doc,actions,None,proofs,folder)
    if added is None:
        return state,checks,retained,proof
    path = folder.parent/"addition"
    key = "lost:"+added["ref"]
    kept = {k:v for k,v in actions.items() if k in retained}
    saved = gate.snapshot(path,gate.assemble(doc,kept,added))
    local = check_pair(state,saved,{},added["ref"])
    all_edits = check_pair(data,saved,kept,added["ref"])
    ok = local["ok"] and all_edits["ok"] and not gate.evidence(key,proofs.get(key,{}))
    checks.append(dict(site=key,ok=ok,rolledBack=not ok,reason="" if ok else "addition veto"))
    if ok:
        return saved,checks,[*retained,key],all_edits
    restored=gate.snapshot(folder.parent/"without-addition",state)
    return restored,checks,retained,proof


def conditioned(parts, corrections, skip):
    """Model the common state after deterministic edits, excluding unresolved peers."""
    neighbors = {}
    for ref, p in parts.items():
        if ref in skip:
            continue
        pads = {pad: (net, [net] if corrections.get(f"open:{ref}.{pad}") == net else actual)
                for pad, (net, actual) in p["pads"].items()}
        v = corrections.get("common:" + ref)
        neighbors[ref] = dict(p, pads=pads, sch=v or p["sch"],
                              pcb=v or corrections.get("value:" + ref) or p["pcb"])
    return neighbors


def geometry(options, extra, parts):
    """Merge two independent enumerations. Do not splice segments across parsed trees."""
    def key(s):
        return (s["kind"], tuple(sorted(s["nets"])), s["pkg"], s["center"], s["t"], s["model"])
    found = {key(x): x for x in extra}
    oldset = {key(x): x for x in options}
    both = found.keys() & oldset.keys()
    if both:
        # Keep the original symbol style for equal physical hypotheses.
        candidates = [dict(oldset[k], ref=found[k]["ref"]) for k in sorted(both)]
    else:
        candidates = list(found.values()) + list(oldset.values())
    # The embedded symbol/package may be unused but still supplies geometry.
    # Never resolve two distinct on-board locations from name order.
    def shape(x):
        return key(x)[:-1]
    if len({shape(x) for x in candidates}) != 1:
        return [], False
    x = candidates[0]
    orphan = not any(p["kind"] == x["kind"] and p["pkg"] == x["pkg"] for p in parts.values())
    return candidates, orphan


def aligned(row, slot):
    return (row["kind"] == slot["kind"] and row["pkg"] == slot["pkg"] and
            sorted(n for n, _ in row["pads"].values()) == sorted(slot["nets"]))


def simulate(ref, part, peers, options, slot, guess, others, facts, folder, independent):
    info, rank, votes, roles, cur, feasible, q, source, values, obs = old.nominate(
        ref, part, peers, slot, options, guess, others, facts, folder)
    proof = old.authority(info, q, votes, guess, source, cur, feasible, obs, independent)
    if options:
        synth = crosscheck.synthesize(ref, part, facts, info, votes, q, feasible,
                                      guess, others, options)
        if synth:
            if not q:
                source = "pin-constrained synthesis"
            q = synth
            proof = old.authority(info, q, votes, guess, source, cur, feasible, obs, independent)
            proof.update(function=True, conflict=info["role"] == "cross_rail")
    scale = 1 if ref[0] == "R" else 1e-12
    trial = dict(ref=ref, missing=bool(options), source=source,
                 role=roles.get(q, "diagnostic"), function=info["role"], basis=info["evidence"],
                 values=values, count=len(values), runs=sum(c["runs"] for c in obs),
                 conditions=obs, feasible=len(feasible), chosen=float(q)*scale if q else None,
                 votes=[dict(si=float(v)*scale, evidence=sorted(votes[v]), weight=sum(votes[v].values()),
                             role=roles.get(v)) for v in rank[:6]])
    return trial, proof, q, votes, feasible


def compatible(doc, original, edits, vacant, proofs, answer):
    """Evaluate the composition, not a sum of independently accepted branch votes."""
    if any(gate.evidence(k, proofs.get(k, {})) for k in edits):
        return None, "unsupported change"
    if vacant and gate.evidence("lost:"+vacant["ref"], proofs.get("lost:"+vacant["ref"], {})):
        return None, "unsupported rating"
    try:
        state = gate.assemble(doc, edits, vacant)
        extra = vacant["ref"] if vacant else None
        if not check_pair(original, state, edits, extra)["ok"]:
            return None, "XML conflict"
        facts, parts, _ = analyze(state)
        checks = verify_constraints(parts, answer["rules"])
        touched = {k.split(":")[1].split(".")[0] for k in edits}
        if extra:
            touched.add(extra)
        if any(r not in checks or not all(checks[r][k] for k in ("test","agrees","connected"))
               for r in touched):
            return None, "connectivity"
        if any(x["block"] for x in remnant.scan(state)):
            return None, "residual"
        return state, "consistent"
    except (KeyError, ValueError, TypeError, ArithmeticError, StopIteration, AttributeError, IndexError):
        return None, "invalid composition"


def search(doc, data, actions, addition, proofs, answer):
    """Bounded subset search with a residual gate on complete proposals.

    Direct corrections use one trusted value per site. The two states of
    each axis are leave unchanged / apply. A vacancy has one extra branch
    for each compatible device. Explore larger sets first. Incomplete
    subsets stay private and cannot displace the required complete solution.
    """
    variants = [None] + addition
    axes = [[(k,v), (k,None)] for k,v in sorted(actions.items())]
    accepted, examined = [], []
    if len(variants) > 16:
        return None, [{"note":"ambiguous devices"}]
    # With many alarms keep the all-edits branch only. Subsets are
    # diagnostics. Missing a partial preview must never cause a release.
    if prod(map(len, axes)) * len(variants) > 32:
        axes = [axis[:1] for axis in axes]
    for values in product(*axes):
        for candidate in variants:
            changes = {k:v for k,v in values if v is not None}
            complete = (len(changes)==len(actions) and (not addition or candidate is not None))
            if not changes and not candidate:
                examined.append(dict(insert=False, edits=0, note="unchanged"))
                continue
            state, why = compatible(doc, data, changes, candidate, proofs, answer)
            if state is not None and not complete:
                why = "partial only"
            if state is not None and complete:
                accepted.append((candidate, state))
            examined.append(dict(insert=bool(candidate), edits=len(changes), note=why))
    if len(accepted) == 1:
        return accepted[0], examined
    return None, examined


def bind(answer, slots):
    """Resolve only one unnumbered passive on an independently unique matched span."""
    if old.chain.valid(answer) or not isinstance(answer, dict) or not slots:
        return answer
    if len({(s["kind"],s["ref"],s["t"],s["center"]) for s in slots}) != 1:
        return answer
    x = slots[0]
    loose = [a for a in answer.get("alerts",[]) if a.get("kind") == "lost"]
    if len(loose) != 1 or loose[0].get("pad") or not re.fullmatch(
            x["kind"]+r"(?:\?+|_?[a-zA-Z][a-zA-Z_]*|)", loose[0].get("ref","")):
        return answer
    return dict(answer, alerts=[dict(a,ref=x["ref"]) if a is loose[0] else a for a in answer["alerts"]])


def stage(data, answer, masked, extra, independent, folder, cache, original_ctx):
    ctx = old.previous.expand(original_ctx)
    facts, parts, doc, clue, prior_slot, prior_opts, proposed, changes, targets = ctx
    guesses, others, valid = old.readings(masked, extra, original_ctx[-1], targets)
    guards = dict(before=remnant.scan(data), after=None)
    opts, orphan = geometry(prior_opts, remnant.slots(doc), parts)
    if opts and not any(v["slot"] for v in guards["before"]):
        matched = []
    else:
        matched = [v for v in opts if any(x["slot"] and tuple(x["slot"]["brd"]) == v["t"]
                   and tuple(x["slot"]["sch"]) == v["center"] and sorted(v["nets"]) == x["nets"]
                   for x in guards["before"])]
    answer, independent = bind(answer, matched), bind(independent, matched)
    valid = bool(valid and old.chain.valid(answer) and answer.get("rules") and old.chain.valid(independent))
    first = old.model_sites(answer) if old.chain.valid(answer) else set()
    probe = old.model_sites(independent) if old.chain.valid(independent) else set()
    pending = set() if valid else {"incomplete audit"}
    direct = {k:v for k,v in changes.items() if not k.startswith("common:")}
    sites = set(direct)
    actions = {k:v for k,v in direct.items() if v is not None}
    proofs = {k:dict(direct=True) for k in actions}
    alerts = {x[7:] for x in set(proposed)|first|probe|set(changes) if x.startswith("common:")}
    suspects = sorted((set(targets) | alerts) & parts.keys())
    skip = {r for r in suspects if "value:"+r not in direct}
    peers = conditioned(parts, actions, skip)
    roles = {r:old.role_spice.identify(facts, peers, r, p)["role"] for r,p in peers.items()}
    cross, trials = {}, []
    constraints = verify_constraints(parts, (answer or {}).get("rules", []))
    for r in sorted(skip):
        key = "common:"+r
        p = parts[r]
        if p["ambiguous"] or not constraints[r]["agrees"]:
            pending.add(key)
            continue
        trial, proof, q, votes, feasible = simulate(
            r, p, peers, [], None, guesses.get(r), others.get(r, []), facts, cache, key in probe)
        roles[r] = trial["function"]
        trials.append(trial)
        decision = crosscheck.shared(r,p,peers,guesses.get(r),votes,q,feasible,trial["conditions"],
                                     roles[r],key in first,key in probe,constraints[r]["state"]=="outside")
        cross[r] = decision
        if decision["alarm"]:
            sites.add(key)
        if decision["hold"]:
            pending.add(key)
        if decision["replace"]:
            proof.update(outlier=True, conflict=False)
            proofs[key] = proof
            actions[key] = marked(q,r[0])
    # Resolve a missing part in the simultaneously corrected network. No
    # rejected, uncertain or open branch may be borrowed as a reference.
    peers = conditioned(parts, actions, {r for r in skip if cross.get(r,{}).get("hold",True)})
    additions = []
    lost = {k for k in proposed if k.startswith("lost:")}
    scanned = {"lost:"+x["ref"] for x in guards["before"] if x["alarm"] and x["ref"]}
    sites.update(scanned)
    if opts:
        x = opts[0]
        r, k = x["ref"], x["kind"]
        key = "lost:"+r
        sites.add(key)
        source = next((a for a,p in targets.items() if a not in parts and aligned(p,x)), None)
        part = dict(pkg=x["pkg"], kind=k, library="", sch="", pcb="", ambiguous=False,
                    pads={str(i):(n,[n]) for i,n in enumerate(x["nets"])})
        slot = prior_slot if prior_slot and aligned(part,prior_slot) else None
        trial, proof, q, votes, feasible = simulate(
            r, part, peers, opts, slot, guesses.get(source), others.get(source,[]),
            facts, cache, False)
        trials.append(trial)
        roles[r] = trial["function"]
        proofs[key] = proof
        # Keep different device definitions separate through the XML and
        # connectivity checks. A tie among valid models is not resolved by order.
        for model in sorted({v["model"] for v in opts}):
            chosen = resolve([v for v in opts if v["model"] == model],q)
            if chosen:
                additions.append(chosen)
        if not additions:
            pending.add(key)
    else:
        if not scanned:
            sites.update(lost)
        if any(v["block"] for v in guards["before"]):
            pending.add("unresolved vacancy")
        if any(k.startswith("lost:") and k[5:] not in parts for k in probe):
            pending.add("review vacancy")
    solution, paths = (search(doc,data,actions,additions,proofs,answer)
                       if valid and (actions or additions) else (None,[]))
    added = solution[0] if solution else None
    if paths and not solution:
        pending.add("joint conflict")
    if additions and not added:
        pending.add("unresolved addition")
    state, checks, retained, witness = transact(
        data, doc, actions, added, proofs, folder.parent/"joint-branches")
    pending.update(sites-set(retained))
    if retained:
        guards["after"] = remnant.scan(state)
        if any(x["block"] for x in guards["after"]):
            pending.add("residual vacancy")
    status = dict(sites=sorted(sites), checks=checks, pending=sorted(pending), roles=roles,
                  preview=retained, candidate=False, rebuilt=False, trials=trials,
                  reason="no supported repair", inspections=guards, cross=cross,
                  joint=dict(paths=paths, orphan=orphan, models=len(additions), solved=bool(solution)))
    if witness:
        status["attest"] = witness
    if pending:
        return dict(status,reason="pending branches")
    if not retained:
        return status
    if not solution or state != solution[1]:
        raise ValueError("joint transaction mismatch")
    touched={key.split(":")[1].split(".")[0] for key in retained}
    after, post, _ = analyze(state)
    audit = verify_constraints(post, answer["rules"])
    observed = old.sweep(after,post,touched,cache)
    status["operating"] = observed
    failures = {t["ref"] for t in observed if not t["complete"] or t["violation"]}
    if failures:
        if added:
            failures.add(added["ref"])
        kept=gate.withdraw(doc,data,actions,added,checks,failures,folder.parent/"joint-rechecked")
        return dict(status,reason="operating veto",preview=kept,
                    pending=sorted((sites-set(kept))|{"operating:"+r for r in failures}))
    outside = [r for r in sorted(touched) if audit[r]["state"]=="outside"]
    saved=gate.snapshot(folder,state)
    if remnant.scan(saved) != guards["after"]:
        raise ValueError("saved inspection mismatch")
    return dict(status,candidate=True,rebuilt=bool(added),preview=[],touched=sorted(touched),
                outside=outside,reason="staged")
