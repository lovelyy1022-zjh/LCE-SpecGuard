"""Read-only in, staged document pair out. Never accept model-provided XML."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from field_facts import analyze, decide, model_sites, read
from field_request import dump
from eagle_spice import serial


def apply_edits(doc, changes):
    touched = set()
    elems = {e.get("name"):e for e in doc["brd"].findall(".//elements/element")}
    symbols = {e.get("name"):e for e in doc["sch"].findall(".//parts/part")}
    nets = {s.get("name"):s for s in doc["brd"].findall(".//signals/signal")}
    for site,target in changes.items():
        if target is None:
            continue
        kind,where = site.split(":",1)
        ref,_,pad = where.partition(".")
        if kind=="open":
            net = nets[target]
            if any(c.get("element")==ref and c.get("pad")==pad for n in nets.values() for c in n.findall("contactref")):
                raise ValueError("occupied pad")
            pos = len(net.findall("contactref"))
            net.insert(pos,ET.Element("contactref",element=ref,pad=pad))
        elif kind in ("value","common"):
            elems[ref].set("value",target)
            if kind=="common":
                symbols[ref].set("value",target)
        else:
            raise ValueError("unsupported edit")
        touched.add(ref)
    return touched


def unchanged(before,after,changes):
    """Reverse just the authorized edits on read-back. Reject any other drift."""
    copy = deepcopy(after)
    for site,target in changes.items():
        if target is None:
            continue
        kind,where = site.split(":",1)
        ref,_,pad = where.partition(".")
        if kind=="open":
            signal, = [x for x in copy["brd"].findall(".//signals/signal") if x.get("name")==target]
            node, = [x for x in signal.findall("contactref") if x.attrib=={"element":ref,"pad":pad}]
            signal.remove(node)
        else:
            for ext,path in [("brd",".//elements/element"),("sch",".//parts/part")]:
                if ext=="sch" and kind!="common":
                    continue
                old, = [x for x in before[ext].findall(path) if x.get("name")==ref]
                new, = [x for x in copy[ext].findall(path) if x.get("name")==ref]
                if new.get("value")!=target:
                    return False
                new.set("value",old.get("value"))
    return serial(copy)==serial(before)


def evaluate(data, answer, folder):
    if not answer:
        answer = {"function":"","rules":[],"alerts":[]}
    facts,parts,before = analyze(data)
    changes,checks,uncertain = decide(facts,parts,answer)
    result = dict(alarm=bool(changes),sites=sorted(changes),raw=sorted(model_sites(answer)),
                  review=bool(uncertain),pending=uncertain,checks=checks,written=False)
    if not any(changes.values()):
        result["review"] |= bool(changes)
        return result
    doc = deepcopy(before)
    touched = apply_edits(doc,changes)
    pair = serial(doc)
    for ext,b in pair.items():
        (folder/("board."+ext)).write_bytes(b)
    saved = read(folder)
    post,parts2,after = analyze(saved)
    residual,audit,hold = decide(post,parts2,dict(answer,alerts=[
        a for a in answer["alerts"] if not (model_sites({"alerts":[a]}) &
                                             {k for k,v in changes.items() if v is not None})]))
    # Keep the original inferred constraints fixed. Any conflicting post-check
    # or an unsupported edited branch prevents automatic publication.
    covered = all(audit[r]["connected"] and audit[r]["agrees"] and audit[r]["state"]=="inside"
                  and audit[r]["test"] is not None for r in touched)
    rollback = saved==pair and unchanged(before,after,changes)
    if not rollback:
        raise ValueError("staging drift")
    accepted = not (uncertain or residual or hold) and covered
    result.update(written=accepted,review=not accepted,post=dict(residual=sorted(residual),
        pending=hold,covered=covered,undoMatches=rollback,checks={r:audit[r] for r in sorted(touched)}))
    if not accepted:
        for ext in pair:
            (folder/("board."+ext)).rename(folder/("draft."+ext))
    return result


def publish(data,answer,dest):
    """Exclusive promotion of a verified directory or a clearly marked draft."""
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(dest)
    dest.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp)/"candidate"
        folder.mkdir()
        result = evaluate(data,answer,folder)
        (folder/"prediction.json").write_text(dump(result),encoding="utf8")
        if dest.exists() or dest.is_symlink():
            raise FileExistsError(dest)
        folder.rename(dest)
    return result
