# -*- coding: utf-8 -*-
"""基线快照、确定性指纹与语义差异比较（任务书 03 §4.2）。

设计要点
- 基线数据来自 ``sch_read()`` 全量回读（器件/属性/引脚几何/网表/导线/标签/符号），
  不是只存图元 ID 的轻量快照。
- 指纹（SHA-256）只对规范化语义内容计算：不含编辑器图元 ID（ID 变化单独报告）。
- 差异比较分三层报告：身份变化（primitiveId 变了但语义一致）、几何变化、连通/属性变化。
- 匿名网络（$1Nxx）以成员集合签名作为连通性键：成员不变只是改名不算连通性变化。
- 属性区分「键不存在」「空值」「非空值」三种状态。
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


class SnapshotUnavailable(RuntimeError):
    """快照/网表数据缺失或结构异常，无法建立可信基线。"""


def _norm_line(line) -> tuple:
    """导线几何规范化为点序列元组（兼容平坦数组与点对列表）。"""
    if not line:
        return ()
    pts: list[tuple] = []
    if isinstance(line[0], (list, tuple)):
        pts = [tuple(p) for p in line]
    else:
        flat = list(line)
        pts = [(flat[i], flat[i + 1]) for i in range(0, len(flat) - 1, 2)]
    return tuple(pts)


def netlist_rows(read_data: dict) -> list[dict]:
    nl = (read_data or {}).get("netlist") or {}
    if not isinstance(nl, dict) or nl.get("error") or not isinstance(nl.get("rows"), list):
        raise SnapshotUnavailable(f"网表不可用: {str(nl)[:200]}")
    return nl["rows"]


def pin_net_map(read_data: dict) -> dict[tuple[str, str], str | None]:
    return {(r.get("designator"), str(r.get("pinNumber"))): (r.get("net") or None) for r in netlist_rows(read_data)}


def _net_group_keys(read_data: dict) -> dict[tuple[str, str], str]:
    """引脚 -> 连通组键。命名网络用网络名；匿名网络用其成员签名。"""
    rows = netlist_rows(read_data)
    members: dict[str, list[str]] = {}
    for r in rows:
        if r.get("net"):
            members.setdefault(r["net"], []).append(f"{r.get('designator')}.{r.get('pinNumber')}")
    out = {}
    for r in rows:
        net = r.get("net") or None
        key_ref = (r.get("designator"), str(r.get("pinNumber")))
        if net is None:
            out[key_ref] = ""
        elif str(net).startswith("$"):
            sig = hashlib.sha256(",".join(sorted(members[net])).encode()).hexdigest()[:12]
            out[key_ref] = f"ANON:{sig}"
        else:
            out[key_ref] = net
    return out


def normalize_baseline(read_data: dict, identity: dict) -> dict:
    """把 sch_read 回读规范化为可持久化、可比较的基线结构。"""
    rows = netlist_rows(read_data)  # 网表缺失直接抛 SnapshotUnavailable，禁止用半截数据当基线
    pin_net = {(r.get("designator"), str(r.get("pinNumber"))): (r.get("net") or None) for r in rows}
    components = {}
    for c in read_data.get("components") or []:
        des = c.get("designator")
        if not des:
            continue
        pins = []
        for p in c.get("pins") or []:
            num = str(p.get("pinNumber"))
            pins.append({
                "pinNumber": num, "pinName": p.get("pinName"),
                "x": p.get("x"), "y": p.get("y"), "side": p.get("side"),
                "net": pin_net.get((des, num)),
            })
        pins.sort(key=lambda p: (len(p["pinNumber"]), p["pinNumber"]))
        props = {str(k): ("" if v is None else str(v)) for k, v in (c.get("otherProperty") or {}).items()}
        components[des] = {
            "primitiveId": c.get("primitiveId"),
            "componentName": c.get("componentName"),
            "symbolName": c.get("symbolName"),
            "footprint": c.get("footprint"),
            "x": c.get("x"), "y": c.get("y"), "rotation": c.get("rotation"),
            "properties": dict(sorted(props.items())),
            "presentPropertyKeys": sorted(props.keys()),
            "pins": pins,
        }
    wires = []
    for w in read_data.get("wires") or []:
        wires.append({"primitiveId": w.get("primitiveId"), "net": w.get("net") or "",
                      "line": [list(pt) for pt in _norm_line(w.get("line"))]})
    labels = []
    for a in read_data.get("netLabels") or []:
        labels.append({"primitiveId": a.get("primitiveId"), "key": a.get("key"),
                       "value": a.get("value"), "x": a.get("x"), "y": a.get("y")})
    flags = []
    for f in read_data.get("netFlags") or []:
        flags.append({"primitiveId": f.get("primitiveId"), "name": f.get("name"),
                      "type": f.get("type"), "x": f.get("x"), "y": f.get("y"),
                      "rotation": f.get("rotation")})
    nets: dict[str, list[str]] = {}
    for r in rows:
        if r.get("net"):
            nets.setdefault(r["net"], []).append(f"{r.get('designator')}.{r.get('pinNumber')}")
    baseline = {
        "identity": dict(identity or {}),
        "components": components,
        "wires": wires,
        "netLabels": labels,
        "netFlags": flags,
        "nets": {k: sorted(v) for k, v in nets.items()},
    }
    baseline["fingerprint"] = fingerprint(baseline)
    return baseline


def _semantic_view(baseline: dict) -> dict:
    """去掉全部 primitiveId 后的语义视图（指纹与连通性比较用）。"""
    comps = {}
    for des, c in (baseline.get("components") or {}).items():
        comps[des] = {k: v for k, v in c.items() if k != "primitiveId"}
    return {
        "components": comps,
        "wires": sorted(([w.get("net", ""), tuple(map(tuple, w.get("line") or []))] for w in baseline.get("wires") or []), key=lambda t: json.dumps(t, ensure_ascii=False)),
        "netLabels": sorted(([a.get("value"), a.get("x"), a.get("y")] for a in baseline.get("netLabels") or []), key=lambda t: json.dumps(t, default=str)),
        "netFlags": sorted(([f.get("name"), f.get("type"), f.get("x"), f.get("y"), f.get("rotation")] for f in baseline.get("netFlags") or []), key=lambda t: json.dumps(t, default=str)),
        "nets": baseline.get("nets") or {},
    }


def fingerprint(baseline: dict) -> str:
    payload = json.dumps(_semantic_view(baseline), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def diff_baselines(before: dict, after: dict) -> dict:
    """独立比较两份基线。consistent=True 当且仅当无语义差异（ID 变化不算不一致）。"""
    diffs: list[dict] = []
    identity_changes: list[dict] = []
    bc, ac = before.get("components") or {}, after.get("components") or {}
    for des in sorted(set(bc) | set(ac)):
        if des not in bc:
            diffs.append({"kind": "component_added", "designator": des})
            continue
        if des not in ac:
            diffs.append({"kind": "component_removed", "designator": des})
            continue
        b, a = bc[des], ac[des]
        if b.get("primitiveId") != a.get("primitiveId"):
            identity_changes.append({"kind": "component_id_changed", "designator": des,
                                     "before": b.get("primitiveId"), "after": a.get("primitiveId")})
        # 属性：区分不存在/空/非空
        for key in sorted(set(b["properties"]) | set(a["properties"])):
            bv = b["properties"].get(key, "__ABSENT__")
            av = a["properties"].get(key, "__ABSENT__")
            if bv != av:
                diffs.append({"kind": "property_changed", "designator": des, "key": key,
                              "before": None if bv == "__ABSENT__" else bv,
                              "after": None if av == "__ABSENT__" else av})
        for field in ("componentName", "symbolName", "footprint", "x", "y", "rotation"):
            if b.get(field) != a.get(field):
                diffs.append({"kind": "geometry_changed", "designator": des, "field": field,
                              "before": b.get(field), "after": a.get(field)})
        bp = {p["pinNumber"]: p for p in b.get("pins") or []}
        ap = {p["pinNumber"]: p for p in a.get("pins") or []}
        for num in sorted(set(bp) | set(ap)):
            if num not in bp or num not in ap:
                diffs.append({"kind": "pin_added_or_removed", "designator": des, "pinNumber": num})
                continue
            if bp[num].get("net") != ap[num].get("net"):
                # 匿名网改名且成员不变时 nets 语义仍可能不同名：以成员签名复核
                if not _anon_equivalent(before, after, des, num):
                    diffs.append({"kind": "pin_net_changed", "designator": des, "pinNumber": num,
                                  "before": bp[num].get("net"), "after": ap[num].get("net")})
            for field in ("pinName", "x", "y", "side"):
                if bp[num].get(field) != ap[num].get(field):
                    diffs.append({"kind": "pin_geometry_changed", "designator": des, "pinNumber": num,
                                  "field": field, "before": bp[num].get(field), "after": ap[num].get(field)})
    # 网络成员（命名网络）
    bn, an = before.get("nets") or {}, after.get("nets") or {}
    for net in sorted(set(bn) | set(an)):
        if str(net).startswith("$"):
            continue  # 匿名网以成员签名判等，已在引脚层处理
        if bn.get(net) != an.get(net):
            diffs.append({"kind": "net_members_changed", "net": net,
                          "before": bn.get(net), "after": an.get(net)})
    # 导线/标签/符号（语义多重集）
    def _multiset(items, keyfn):
        from collections import Counter
        return Counter(keyfn(x) for x in items)
    bw = _multiset(before.get("wires") or [], lambda w: (w.get("net", ""), tuple(map(tuple, w.get("line") or []))))
    aw = _multiset(after.get("wires") or [], lambda w: (w.get("net", ""), tuple(map(tuple, w.get("line") or []))))
    if bw != aw:
        for key in sorted(set(bw - aw) | set(aw - bw)):
            diffs.append({"kind": "wire_changed", "net": key[0], "line": [list(p) for p in key[1]],
                          "beforeCount": bw.get(key, 0), "afterCount": aw.get(key, 0)})
    # ID 层导线变化（语义一致也记录）
    bid = {w.get("primitiveId") for w in before.get("wires") or []}
    aid = {w.get("primitiveId") for w in after.get("wires") or []}
    if bid != aid and bw == aw:
        identity_changes.append({"kind": "wire_ids_changed", "beforeCount": len(bid), "afterCount": len(aid)})
    for label_key, items_b, items_a in (
        ("netLabel", before.get("netLabels") or [], after.get("netLabels") or []),
        ("netFlag", before.get("netFlags") or [], after.get("netFlags") or []),
    ):
        if label_key == "netLabel":
            kb = _multiset(items_b, lambda a: (a.get("value"), a.get("x"), a.get("y")))
            ka = _multiset(items_a, lambda a: (a.get("value"), a.get("x"), a.get("y")))
        else:
            kb = _multiset(items_b, lambda a: (a.get("name"), a.get("type"), a.get("x"), a.get("y"), a.get("rotation")))
            ka = _multiset(items_a, lambda a: (a.get("name"), a.get("type"), a.get("x"), a.get("y"), a.get("rotation")))
        if kb != ka:
            diffs.append({"kind": f"{label_key}_changed", "before": sum(kb.values()), "after": sum(ka.values())})
    return {"consistent": not diffs, "differences": diffs, "identityChanges": identity_changes}


def _anon_equivalent(before: dict, after: dict, des: str, num: str) -> bool:
    bn = (before.get("nets") or {})
    an = (after.get("nets") or {})
    ref = f"{des}.{num}"
    def find(nets):
        for name, members in nets.items():
            if ref in members:
                return name, sorted(members)
        return None, []
    bname, bmem = find(bn)
    aname, amem = find(an)
    if bname and aname and str(bname).startswith("$") and str(aname).startswith("$"):
        return bmem == amem
    return False


# ------------------------------------------------------------------ PCB 基线（任务书04阶段B）

def normalize_pcb(read_data: dict, identity: dict) -> dict:
    """规范化 PCB 回读：器件（含焊盘网络）、网络名、走线/过孔语义集合、板框。

    焊盘归属优先取器件内嵌 pads[]，其次顶层 pads[] 的 designator 字段；
    都没有时 padMappingAvailable=False，差异核验相应部分标未知（B1 能力限制如实记录）。
    """
    if not isinstance(read_data, dict) or "components" not in read_data:
        raise SnapshotUnavailable("PCB 回读结构异常：缺少 components")
    # 顶层 pads 按 designator 归组（若 API 提供）
    top_pads: dict[str, dict] = {}
    for pad in read_data.get("pads") or []:
        des = pad.get("designator")
        if des:
            top_pads.setdefault(des, {})[str(pad.get("padNumber"))] = pad.get("net") or None
    components = {}
    mapping_available = False
    for c in read_data.get("components") or []:
        des = c.get("designator")
        if not des:
            continue
        pads = {}
        conflicts = []
        pads_known = False
        embedded = c.get("pads") or []
        if embedded:
            mapping_available = True
            pads_known = True
            for pp in embedded:
                num = str(pp.get("padNumber"))
                net = pp.get("net") or None
                if num in pads and pads[num] != net:
                    conflicts.append(num)  # 一号多焊盘且网络矛盾
                pads[num] = net
        elif des in top_pads:
            mapping_available = True
            pads_known = True
            pads = dict(top_pads[des])
        components[des] = {
            "primitiveId": c.get("primitiveId"), "footprint": c.get("footprint"),
            "layer": c.get("layer"), "x": c.get("x"), "y": c.get("y"),
            "rotation": c.get("rotation"), "padCount": c.get("padCount"),
            "pads": dict(sorted(pads.items())), "padsKnown": pads_known,
            "padConflicts": sorted(set(conflicts)),
        }
    def _line_key(l):
        return (l.get("net") or "", l.get("layer"), l.get("startX"), l.get("startY"), l.get("endX"), l.get("endY"), l.get("lineWidth"))
    def _via_key(v):
        return (v.get("net") or "", v.get("x"), v.get("y"), v.get("diameter"), v.get("holeDiameter"))
    outline = read_data.get("outline") or {}
    baseline = {
        "identity": dict(identity or {}),
        "components": components,
        "padMappingAvailable": mapping_available,
        "netNames": sorted(str(n) for n in (read_data.get("netNames") or []) if n),
        "lines": sorted((_line_key(l) for l in read_data.get("lines") or []), key=lambda t: json.dumps(t, default=str)),
        "vias": sorted((_via_key(v) for v in read_data.get("vias") or []), key=lambda t: json.dumps(t, default=str)),
        "outline": {"count": outline.get("count"), "bbox": outline.get("bbox")} if isinstance(outline, dict) else {},
        "counts": read_data.get("counts") or {},
    }
    baseline["fingerprint"] = pcb_fingerprint(baseline)
    return baseline


def _pcb_semantic(pre: dict) -> dict:
    comps = {}
    for des, c in (pre.get("components") or {}).items():
        comps[des] = {k: v for k, v in c.items() if k != "primitiveId"}
    return {"components": comps, "netNames": pre.get("netNames") or [],
            "lines": [list(x) for x in pre.get("lines") or []], "vias": [list(x) for x in pre.get("vias") or []],
            "outline": pre.get("outline") or {}}


def pcb_fingerprint(pre: dict) -> str:
    payload = json.dumps(_pcb_semantic(pre), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def diff_pcb(before: dict, after: dict) -> dict:
    bc, ac = before.get("components") or {}, after.get("components") or {}
    added = sorted(set(ac) - set(bc))
    removed = sorted(set(bc) - set(ac))
    moved, pad_changes = [], []
    for des in sorted(set(bc) & set(ac)):
        b, a = bc[des], ac[des]
        for f in ("footprint", "layer", "x", "y", "rotation"):
            if b.get(f) != a.get(f):
                moved.append({"designator": des, "field": f, "before": b.get(f), "after": a.get(f)})
        for num in sorted(set(b.get("pads") or {}) | set(a.get("pads") or {})):
            if (b.get("pads") or {}).get(num) != (a.get("pads") or {}).get(num):
                pad_changes.append({"designator": des, "padNumber": num,
                                    "before": (b.get("pads") or {}).get(num), "after": (a.get("pads") or {}).get(num)})
    from collections import Counter
    bl, al = Counter(tuple(x) for x in before.get("lines") or []), Counter(tuple(x) for x in after.get("lines") or [])
    bv, av = Counter(tuple(x) for x in before.get("vias") or []), Counter(tuple(x) for x in after.get("vias") or [])
    return {
        "addedComponents": added, "removedComponents": removed,
        "movedOrChanged": moved, "padNetChanges": pad_changes,
        "netNamesAdded": sorted(set(after.get("netNames") or []) - set(before.get("netNames") or [])),
        "netNamesRemoved": sorted(set(before.get("netNames") or []) - set(after.get("netNames") or [])),
        "linesAdded": sum((al - bl).values()), "linesRemoved": sum((bl - al).values()),
        "viasAdded": sum((av - bv).values()), "viasRemoved": sum((bv - av).values()),
        "padMappingAvailable": bool(before.get("padMappingAvailable") or after.get("padMappingAvailable")),
    }
