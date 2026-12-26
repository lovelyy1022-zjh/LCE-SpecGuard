"""Offline EAGLE interventions and independent post-run XML audit.

prepare({project_id: {"sch": bytes, "brd": bytes}}, root) gives the runner
only root/inbox/<opaque>/board.{sch,brd}. Keep root/truth inaccessible to it.
score(root, out) reads out/<opaque>/prediction.json with {"alarm": bool,
"sites": [str], "review": bool (optional)} and any board or draft file pair.
Neither the grader nor generator imports the repair engine or a simulator.
"""
from collections import Counter, defaultdict
from collections.abc import Mapping
from copy import deepcopy
from fractions import Fraction
from hashlib import sha256
from pathlib import Path
import json
import random
import re
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

SEED = 274819
_EXT = ("sch", "brd")
_PREFIX = b'<?xml version="1.0" encoding="utf-8"?>\n<!DOCTYPE eagle SYSTEM "eagle.dtd">\n'
_REF = {"part":"name", "instance":"part", "pinref":"part", "element":"name", "contactref":"element"}
_SCALE = {"":0, "R":0, "k":3, "K":3, "M":6, "p":-12, "n":-9, "u":-6, "µ":-6, "μ":-6, "m":-3}


def _pack(obj):
    return (json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))+"\n").encode()


def _digest(data):
    return sha256(data).hexdigest()


def _parse(pair):
    doc = {}
    for ext, kind in zip(_EXT, ("schematic", "board")):
        raw = pair[ext]
        if (not isinstance(raw, bytes) or len(raw) > 64*1024*1024 or b"\0" in raw
                or b"<!ENTITY" in raw.upper()):
            raise ValueError("unsafe or oversized XML")
        x = ET.fromstring(raw)
        if x.tag != "eagle" or len(x.findall("drawing/"+kind)) != 1:
            raise ValueError("not a paired EAGLE drawing")
        # Preserve meaningful text, including spaces within labels.
        for node in x.iter():
            if len(node) and not (node.text or "").strip():
                node.text = None
            if not (node.tail or "").strip():
                node.tail = None
        doc[ext] = x
    return doc


def _serialize(doc):
    return {k:_PREFIX + ET.tostring(doc[k], encoding="utf-8") for k in _EXT}


def _value(ref, text):
    if not re.fullmatch(r"[RC]\d+", ref or "") or not text:
        return None
    suffix = r"([RkKM]?)(?:Ω|[Oo][Hh][Mm])?" if ref[0] == "R" else r"([pnuµμm]?)F?"
    m = re.fullmatch(r"([0-9]{1,18}(?:\.[0-9]{1,18})?)" + suffix + r"(\+?/\d+V\+?)?", text)
    if m:
        return Fraction(m[1]) * Fraction(10)**_SCALE[m[2]], m[3] or ""
    return None


def _index(nodes):
    result = {x.get("name"):x for x in nodes}
    if None in result or len(result) != len(nodes):
        raise ValueError("ambiguous object names")
    return result


def _objects(doc):
    sch, brd = doc["sch"], doc["brd"]
    parts = _index(sch.findall("./drawing/schematic/parts/part"))
    elems = _index(brd.findall("./drawing/board/elements/element"))
    signals = _index(brd.findall("./drawing/board/signals/signal"))
    contacts = defaultdict(list)
    for name, signal in signals.items():
        for node in signal.findall("contactref"):
            contacts[node.get("element")].append((name, signal, node))
    return parts, elems, contacts


def _targets(doc):
    parts, elems, contacts = _objects(doc)
    pins = defaultdict(list)
    for net in doc["sch"].findall(".//nets/net"):
        for pin in net.findall("segment/pinref"):
            pins[pin.get("part")].append((pin.get("gate"), pin.get("pin"), net.get("name")))
    instances = defaultdict(list)
    for x in doc["sch"].findall(".//instances/instance"):
        instances[x.get("part")].append(x.get("gate"))
    devices = defaultdict(list)
    for lib in doc["sch"].findall("./drawing/schematic/libraries/library"):
        for ds in lib.findall("./devicesets/deviceset"):
            for device in ds.findall("./devices/device"):
                devices[lib.get("name"), ds.get("name"), device.get("name")].append((lib.get("urn"), device))
    packages = defaultdict(list)
    for lib in doc["brd"].findall("./drawing/board/libraries/library"):
        for pkg in lib.findall("./packages/package"):
            packages[lib.get("name"),pkg.get("name")].append((lib.get("urn"),pkg))
    result = []
    for ref in sorted(parts.keys() & elems.keys()):
        p, e = parts[ref], elems[ref]
        raw = p.get("value")
        q = _value(ref, raw)
        if not q or q[0] <= 0 or raw != e.get("value") or not e.get("package"):
            continue
        a, b = pins[ref], contacts[ref]
        if (len(a) != 2 or len(b) != 2 or len(instances[ref]) != 1 or
                any(not all(row) or row[0] != instances[ref][0] for row in a) or
                any(not c.get("pad") or not n for n, _, c in b)):
            continue
        board = {c.get("pad"):n for n, _, c in b}
        if (len(board) != 2 or len(set(board.values())) != 2 or len({p for _,p,n in a}) != 2
                or {n for _,_,n in a} != set(board.values())):
            continue
        # Reject ambiguous pin maps, multi-gate packs and hidden unconnected terminals.
        ds = [d for urn,d in devices[p.get("library"), p.get("deviceset"), p.get("device")]
              if not p.get("library_urn") or p.get("library_urn") == urn]
        if len(ds) != 1 or ds[0].get("package") != e.get("package"):
            continue
        physical = [pkg for urn,pkg in packages[e.get("library"),e.get("package")]
                    if not e.get("library_urn") or urn == e.get("library_urn")]
        if physical:
            pads = [n.get("name") for n in physical[0] if n.tag in ("pad","smd")]
            if len(physical) != 1 or len(pads) != 2 or set(pads) != set(board):
                continue
        connects = ds[0].findall("./connects/connect")
        mapping = {(c.get("gate"),c.get("pin")):c.get("pad") for c in connects}
        if len(connects) == 2 and all(board.get(mapping.get((g,pin))) == n for g,pin,n in a):
            result.append(ref)
    return result


def eligible(pair):
    return _targets(_parse(pair))


def _write_pair(folder, pair):
    folder.mkdir(parents=True)
    for ext in _EXT:
        (folder/("board."+ext)).write_bytes(pair[ext])
    return {ext:_digest(pair[ext]) for ext in _EXT}


def _read_pair(folder, prefix="board"):
    return {k:(folder/(prefix+"."+k)).read_bytes() for k in _EXT}


def _seal_read(folder, seal):
    if set(p.name for p in folder.iterdir()) != {"board.sch","board.brd"}:
        raise ValueError("sealed file inventory changed")
    pair = _read_pair(folder)
    if {k:_digest(v) for k,v in pair.items()} != seal:
        raise ValueError("sealed pair changed")
    return pair


def _wrong(ref, value, rng, prefer_high, excluded):
    v = _value(ref, value)[0]
    units = [(1,""), (1000,"K"), (10**6,"M")] if ref.startswith("R") else [
        (Fraction(1,10**12),"pF"), (Fraction(1,10**9),"nF"), (Fraction(1,10**6),"uF")]
    bank = [(base*m, str(m)+suffix) for base,suffix in units
            for m in (1, 2, 3, 5, 10, 22, 33, 47, 68, 100, 220, 330, 470)]
    if ref.startswith("R"):
        bank = [(q,s) for q,s in bank if q <= 10**7]
    bank = [(q,s) for q,s in bank if s != excluded]
    high = [s for q,s in bank if q >= 20*v]
    low = [s for q,s in bank if 20*q <= v]
    return rng.choice((high if prefer_high else low) or high or low)


def _rewrite(doc, ref, zeros):
    p,e,_ = _objects(doc)
    old = p[ref].get("value")
    m = re.match(r"\d+(?:\.\d+)?", old)
    new = m[0]+("." if "." not in m[0] else "")+"0"*zeros+old[m.end():]
    if _value(ref, old) != _value(ref, new):
        raise ValueError("unsupported equivalent notation")
    for obj in (p[ref], e[ref]):
        obj.set("value", new)


def _delete(doc, ref):
    for ext,parent,child in (("sch","parts","part"), ("sch","instances","instance"),
            ("sch","segment","pinref"), ("brd","elements","element"), ("brd","signal","contactref")):
        for container in doc[ext].findall(".//"+parent):
            for x in container.findall(child):
                if x.get(_REF[child]) == ref:
                    container.remove(x)


def _inject(doc, ref, mode, rng, high=True, exclude_pad=None, excluded=None):
    parts, elems, contacts = _objects(doc)
    if mode == "open":
        _, parent, pin = rng.choice([c for c in contacts[ref] if c[2].get("pad") != exclude_pad])
        parent.remove(pin)
        return f"open:{ref}.{pin.get('pad')}"
    if mode == "lost":
        _delete(doc, ref)
    elif mode in ("common", "value"):
        wrong = _wrong(ref, parts[ref].get("value"), rng, high, excluded)
        elems[ref].set("value", wrong)
        if mode == "common":
            parts[ref].set("value", wrong)
    else:
        raise ValueError("unknown intervention")
    return mode+":"+ref


def _variants(base, refs, rng):
    yield "main", "clean", base, [], None
    alt = deepcopy(base)
    _rewrite(alt, rng.choice(refs), 1)
    yield "main", "notation", alt, [], None
    alt = deepcopy(base)
    for ext,path in (("sch","parts"), ("brd","elements")):
        container = alt[ext].find(".//"+path)
        container[:] = list(reversed(container))
    if _serialize(alt) == _serialize(base):
        # Even a one-device board has two pin references on distinct nets.
        nets = alt["sch"].find(".//nets")
        nets[:] = list(reversed(nets))
        if _serialize(alt) == _serialize(base):
            _rewrite(alt, rng.choice(refs), 2)
    yield "main", "order", alt, [], None

    plan = [("value", ["value"]), ("open", ["open"]), ("common", ["common"]),
            ("common", ["common"]), ("lost", ["lost"])]
    if len(refs) > 1:
        plan += [("lost", ["lost"]), ("common-open", ["common","open"]),
                 ("common-value", ["common","value"]), ("open-open", ["open","open"]),
                 ("lost-open", ["lost","open"])]
    picks = {mode:rng.sample(refs, min(2, len(refs))) for mode in ("common","lost")}
    prior = None
    for kind, modes in plan:
        chosen = [picks[kind].pop()] if kind in picks and picks[kind] else rng.sample(refs, len(modes))
        trial = deepcopy(base)
        if kind == "common":
            sites = [_inject(trial, chosen[0], kind, rng, high=prior is None, excluded=prior)]
            prior = _objects(trial)[0][chosen[0]].get("value")
        else:
            sites = [_inject(trial,r,m,rng, high=bool(rng.getrandbits(1)))
                     for r,m in zip(chosen,modes)]
        yield "main", kind, trial, sites, None

    # Reclose one contact exactly, preserving every other change. All three
    # checkpoints use the same equivalent signal declaration order.
    restored = rng.choice(refs)
    target = rng.choice([r for r in refs if r != restored] or refs)
    fixed_pad = rng.choice(_objects(base)[2][restored])[2].get("pad")
    for mode in (None, "common", "open"):
        trial = deepcopy(base)
        signals = trial["brd"].find("./drawing/board/signals")
        signals[:] = list(reversed(signals))
        _, parent, pin = next(c for c in _objects(trial)[2][restored] if c[2].get("pad") == fixed_pad)
        index = list(parent).index(pin)
        parent.remove(pin)
        site = "open:"+restored+"."+pin.get("pad")
        remaining = [_inject(trial, target, mode, rng, exclude_pad=pin.get("pad")
                     if target == restored else None)] if mode else []
        parent.insert(index, pin)
        yield "residual", mode or "clean", trial, remaining, site


def prepare(pairs, root: Path):
    """Generate once, without exposing project IDs, injection descriptions or labels to the runner."""
    root = Path(root)
    if not isinstance(pairs, Mapping) or not pairs:
        raise ValueError("empty project set")
    root.mkdir(parents=True, exist_ok=True)
    if any((root/k).exists() for k in ("inbox","truth")):
        raise FileExistsError("refusing to replace a prepared trial")
    manifest = {"seed":SEED, "originals":{}, "cases":{}}
    seen = set()
    with TemporaryDirectory(dir=root) as tmp:
        tmp = Path(tmp)
        truth = tmp/"truth"
        for board,pair in sorted(pairs.items(), key=lambda p:str(p[0])):
            doc = _parse(pair)
            refs = _targets(doc)
            if not refs:
                raise ValueError(f"no eligible two-terminal passives on {board}")
            origin = _digest(_pack([_digest(pair[e]) for e in _EXT]))
            if origin in manifest["originals"]:
                raise ValueError("duplicate original pair")
            manifest["originals"][origin] = _write_pair(truth/"originals"/origin,pair)
            rng = random.Random(f"{SEED}:{origin}")
            for group, kind, candidate, sites, repaired in _variants(doc,refs,rng):
                data = _serialize(candidate)
                fingerprint = _digest(_pack([_digest(data[e]) for e in _EXT]))
                if fingerprint in seen:
                    raise ValueError("duplicate anonymous pair")
                seen.add(fingerprint)
                key = _digest(_pack([origin, fingerprint, SEED]))[:24]
                manifest["cases"][key] = dict(board=board, origin=origin, group=group,
                    kind=kind, sites=sites, repaired=repaired, files=_write_pair(tmp/"staged"/key, data))
        # Never encode intervention order in inbox directory or file creation times.
        for key in sorted(manifest["cases"]):
            data = _seal_read(tmp/"staged"/key, manifest["cases"][key]["files"])
            _write_pair(tmp/"inbox"/key,data)
        raw = _pack(manifest)
        (truth/"manifest.json").write_bytes(raw)
        seal = _digest(raw)
        (truth/"seal.sha256").write_text(seal+"\n",encoding="ascii")
        (tmp/"truth").rename(root/"truth")
        (tmp/"inbox").rename(root/"inbox")
    def counts(group):
        cases = [x for x in manifest["cases"].values() if x["group"] == group]
        normal = sum(not x["sites"] for x in cases)
        return dict(n=len(cases), normal=normal, defects=len(cases)-normal)
    return dict(**counts("main"), residual=counts("residual"), total=len(seen),
                boards=len(pairs), seal=seal)


def _view(doc, sites=()):
    """Keep a complete tree, masking only named injection sites, and collect their contents."""
    masks = {}
    for s in sites:
        kind, key = s.split(":",1)
        ref, _, pad = key.partition(".")
        masks[ref] = (kind,pad,s)
    selected = {s:[] for s in sites}

    def visit(x, path):
        attrs = dict(x.attrib)
        tag = x.tag
        ref = x.get(_REF.get(tag,""))
        if tag in ("part","element") and ref and "value" in attrs:
            val = _value(ref, attrs["value"])
            if val:
                attrs["value"] = f"\0{val[0]}{val[1]}"
        mask = masks.get(ref)
        if mask:
            kind, pad, site = mask
            if (kind == "common" and tag in ("part","element")) or (kind == "value" and tag == "element"):
                selected[site].append((path,tag,attrs.pop("value","")))
        ident = tuple(sorted(attrs.items()))
        here = path + ((tag,ident),)
        children = []
        for child in x:
            z = visit(child,here)
            if z is not None:
                children.append(z)
        # Polygon vertices define a path. Reordering them can change real copper.
        if not any(c[0] == "vertex" for c in children):
            children.sort()
        row = (tag, ident, x.text or "", x.tail or "", tuple(children))
        if mask and (kind == "lost" or (kind == "open" and tag == "contactref" and x.get("pad")==pad)):
            selected[site].append((path,row))
            return None
        return row
    tree = tuple(visit(doc[k],()) for k in _EXT)
    return tree, {s:sorted(items) for s,items in selected.items()}


def _audit(folder, prefix, original, sites):
    files = [folder/(prefix+"."+ext) for ext in _EXT]
    written = any(p.exists() for p in files)
    row = dict(written=written, exact=False, partial=False, collateral=False, invalid=False,
               fixed=[], remaining=list(sites))
    if not written:
        return row
    try:
        candidate = _parse(_read_pair(folder,prefix))
        row["exact"] = _view(candidate)[0] == _view(original)[0]
        if row["exact"]:
            row.update(fixed=list(sites), remaining=[])
            return row
        before, pristine = _view(original,sites)
        after, actual = _view(candidate,sites)
        fixed = [s for s in sites if pristine[s] and pristine[s] == actual[s]]
        row.update(collateral=before != after, partial=0 < len(fixed) < len(sites),
                   fixed=fixed, remaining=[s for s in sites if s not in fixed])
    except (KeyError, ValueError, OSError, ET.ParseError, RecursionError, LookupError):
        row["invalid"] = True
    return row


def _unique(items):
    d = dict(items)
    if len(d) != len(items):
        raise ValueError("duplicate field")
    return d


def _prediction(path):
    try:
        p = json.loads(path.read_bytes(), object_pairs_hook=_unique)
        alarm, refs, review = p["alarm"], p["sites"], p.get("review",False)
        if (type(alarm) is not bool or type(review) is not bool or not isinstance(refs,list)
                or not all(isinstance(x,str) and x for x in refs)
                or len(refs) != len(set(refs)) or p.get("failed")):
            raise ValueError("invalid prediction")
        return alarm,sorted(refs),review,False
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        return False,[],False,True


def _writes(rows, key):
    written = [x for x in rows if x[key]["written"]]
    return dict(written=len(written), normalWrites=sum(not x["expected"] for x in written),
                misrepair=sum(not x[key]["exact"] for x in written),
                fullyRestored=sum(bool(x["expected"]) and x[key]["exact"] for x in written),
                partial=sum(x[key]["partial"] for x in written),
                collateral=sum(x[key]["collateral"] for x in written),
                invalidWrites=sum(x[key]["invalid"] for x in written),
                fixedSites=sum(len(x[key]["fixed"]) for x in written),
                remainingSites=sum(len(x[key]["remaining"]) for x in written))


def _summary(rows):
    bad = [r for r in rows if r["expected"]]
    normal = len(rows)-len(bad)
    stats = dict(n=len(rows),normal=normal,defects=len(bad),
        correct=sum(r["correct"] for r in rows), failed=sum(r["failed"] for r in rows),
        hits=sum(r["alarm"] for r in bad),
        falseAlerts=sum(r["alarm"] and not r["expected"] for r in rows),
        sites=sum(len(r["expected"]) for r in rows),
        reportedSites=sum(len(r["reported"]) for r in rows),
        siteHits=sum(len(r["matched"]) for r in rows),
        exactSets=sum(r["alarm"] and r["reported"] == r["expected"] for r in bad),
        review=sum(r["review"] for r in rows),
        **_writes(rows,"boardAudit"), draft=_writes(rows,"draft"))
    for tag, top, bottom in (("accuracy","correct","n"),("recall","hits","defects"),
                            ("falsePositiveRate","falseAlerts","normal"),
                            ("siteRecall","siteHits","sites"),("sitePrecision","siteHits","reportedSites"),
                            ("restorationRate","fullyRestored","defects")):
        stats[tag] = round(stats[top]/stats[bottom],6) if stats[bottom] else None
    return stats


def _breakdown(rows):
    result = _summary(rows)
    for key, name in (("board","byBoard"),("kind","byKind")):
        groups = defaultdict(list)
        for r in rows:
            groups[str(r[key])].append(r)
        result[name] = {k:_summary(v) for k,v in sorted(groups.items())}
    return result


def score(root: Path, out: Path):
    """Read-only. Missing predictions fail classification; partial writes are misrepairs.

    Site hits require a formal alarm. A correct normal rewrite is not a defect
    restoration. Only actual board files count as published. Drafts are separate.
    """
    root, out = Path(root), Path(out)
    truth = root/"truth"
    raw = (truth/"manifest.json").read_bytes()
    if _digest(raw) != (truth/"seal.sha256").read_text(encoding="ascii").strip():
        raise ValueError("manifest seal changed")
    manifest = json.loads(raw, object_pairs_hook=_unique)
    if set(p.name for p in (root/"inbox").iterdir()) != set(manifest["cases"]):
        raise ValueError("inbox inventory changed")
    rows = []
    by_origin = defaultdict(list)
    for case, item in sorted(manifest["cases"].items()):
        by_origin[item["origin"]].append((case,item))
    for origin, pending in by_origin.items():
        original = _parse(_seal_read(truth/"originals"/origin,manifest["originals"][origin]))
        for case, item in pending:
            _seal_read(root/"inbox"/case,item["files"])
            folder = out/case
            alarm, reported, review, failed = _prediction(folder/"prediction.json")
            expected = sorted(item["sites"])
            matched = sorted(set(expected) & set(reported)) if alarm else []
            rows.append(dict(case=case,board=item["board"],group=item["group"],kind=item["kind"],
                expected=expected, reported=reported, matched=matched,
                alarm=alarm, review=review, failed=failed,
                correct=not failed and alarm==bool(expected),
                boardAudit=_audit(folder,"board",original,expected),
                draft=_audit(folder,"draft",original,expected)))
    return dict(**_breakdown([x for x in rows if x["group"]=="main"]),
                multi=_summary([x for x in rows if x["group"]=="main" and len(x["expected"])>1]),
                residual=_breakdown([x for x in rows if x["group"]=="residual"]),
                rows=rows, seal=_digest(raw))
