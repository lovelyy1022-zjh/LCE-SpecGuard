"""Single missing passive previews from a damaged EAGLE pair only.

supported=False marks a conditional reference design or an explicit hypothesis.
The caller must not auto-release these previews.
"""
from fractions import Fraction

import device_limits as limits
from fresh_limits import clue
from joint_scan import check_pair, gate, resolve
from reaudit import verify_delta
from recover_slot import anonymous
import vacancy


def _ref(doc, kind):
    if kind == "R":
        return anonymous(doc)
    used = {obj.attrib["name"] for ext, tag in (("sch", "part"), ("brd", "element"))
            for obj in doc[ext].iter(tag)}
    return next(("C"+str(i) for i in range(90001, 100000) if "C"+str(i) not in used), None)


def _witness(data, slot):
    hits = [s for s in vacancy.scan(data) if s["block"]]
    if len(hits) != 1:
        return False
    audit = hits[0]
    pos = audit["slot"]
    return bool(pos and audit["alarm"] and audit["ref"] == slot["ref"]
                and tuple(pos["sch"]) == slot["center"] and tuple(pos["brd"]) == slot["t"]
                and pos["tr"] == slot["tr"] and pos["rot"] == slot["rot"]
                and sorted(audit["nets"]) == sorted(slot["nets"])
                and "2 route leaves" in audit["evidence"])


def _reject(why):
    return None, dict(ref="", supported=False, reason=why)


def propose(data):
    facts, parts, doc = limits.analyze(data)
    if any(not limits.joined(p) or p["sch"] != p["pcb"] for p in parts.values()):
        return _reject("unresolved edits")
    slots = vacancy.slots(doc)
    if len(slots) != 1:
        return _reject("no unique landing")
    slot = slots[0]
    kind = slot["kind"]
    if slot.get("fixed") or any(clue(kind, s) for s in slot["model"] + (slot["pkg"],)):
        return _reject("embedded nominal")
    if (limits.disputed(doc).intersection(slot["nets"])
            or all(slot["hints"].get(k) for k in ("direct", "floatingLabel"))
            or not _witness(data, slot)):
        return _reject("unconfirmed paired gap")
    ref = _ref(doc, kind)
    if not ref:
        return _reject("no free anonymous designator")
    choices = limits.rules(facts, parts, ref, kind, slot["nets"])
    if len(choices) != 1:
        return _reject("no unique operating mode")
    row = choices[0]
    basis = next((k for k in ("nominal", "recommendation", "hypothesis") if row.get(k)), None)
    if not basis:
        return _reject("range only")
    q = Fraction(str(row[basis]))
    addition = resolve([dict(slot, ref=ref)], q)
    if not addition:
        return _reject("insertion conflict")
    edited = gate.assemble(doc, {}, addition)
    if not check_pair(data, edited, {}, ref)["ok"] or verify_delta(data, edited, ["lost:"+ref]):
        return _reject("inverse audit")
    if any(x["block"] for x in vacancy.scan(edited)):
        return _reject("residual geometry")
    after = limits.scan(edited)
    verified = [s for s in after if s["ref"] == ref]
    if (len(verified) != 1 or verified[0]["mode"] != row["mode"]
            or verified[0].get(basis) != q or verified[0]["measuredNominal"] != q
            or verified[0].get("conditional") or any(s["violation"] for s in after)):
        return _reject("electrical recheck")
    return edited, dict(verified[0], basis=basis, preview=True, terminals=2,
                        inverse=True, delta=True, originalRefKnown=False)
