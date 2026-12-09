# -*- coding: utf-8 -*-
"""电气拓扑图构建器（Electrical Graph Builder）。

为什么需要它
    `sch_read()` 为了「探测完整性」会吐出每个引脚的 `bodyBBox` / `direction` / `length` /
    `pinId`，单次响应 100 KB 级别。大模型真正需要推理的只有三样：

        1. 这个器件是什么（位号 / 型号 / 参数 / LCSC / MPN / 封装）
        2. 它的每个引脚接在哪（pinNumber / pinName / net）
        3. 每个网络上还挂着谁（Net-Centric 连接表）

    本模块把 `sch_read()` 的原始输出**压缩成可直接塞进 Prompt 的电气画像**，
    同时保留引脚坐标（几何推理要用），但只在器件内联一次，不再重复 bodyBBox。

典型压缩比
    555呼吸灯板：原始 100 KB+ -> 约 25 KB（-75%），信息无损（丢掉的全是渲染噪声）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

# 这些属性对电气推理有价值，其余（3D 模型、数据手册 URL、封装描述）一律丢弃
_KEEP_PROPS = {
    "Value": "value",
    "Supplier Part": "lcsc",
    "Manufacturer Part": "mpn",
    "Manufacturer": "manufacturer",
    "Supplier Footprint": "supplierFootprint",
    "Tolerance": "tolerance",
    "Voltage Rating": "voltageRating",
    "Power(Watts)": "power",
    "Dielectric": "dielectric",
    "Type": "type",
}


@dataclass
class PinView:
    """一个引脚在电气画像里的样子。"""

    pinNumber: str
    pinName: str
    net: str | None
    x: float | None = None
    y: float | None = None
    side: str | None = None

    def as_dict(self) -> dict:
        d: dict[str, Any] = {
            "pinNumber": self.pinNumber,
            "pinName": self.pinName,
            "net": self.net,
        }
        if self.x is not None:
            d["x"] = self.x
        if self.y is not None:
            d["y"] = self.y
        if self.side:
            d["side"] = self.side
        return d

    def ref(self, designator: str) -> str:
        return f"{designator}.{self.pinNumber}"


@dataclass
class ComponentView:
    """一个器件在电气画像里的样子。"""

    designator: str
    primitive_id: str
    name: str | None = None
    value: str | None = None
    lcsc: str | None = None
    mpn: str | None = None
    footprint: str | None = None
    x: float | None = None
    y: float | None = None
    rotation: float | None = None
    pins: list[PinView] = field(default_factory=list)
    extra: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict:
        d: dict[str, Any] = {"designator": self.designator}
        if self.name:
            d["name"] = self.name
        if self.value:
            d["value"] = self.value
        if self.lcsc:
            d["lcsc"] = self.lcsc
        if self.mpn:
            d["mpn"] = self.mpn
        if self.footprint:
            d["footprint"] = self.footprint
        if self.x is not None:
            d["x"] = self.x
        if self.y is not None:
            d["y"] = self.y
        if self.rotation:
            d["rotation"] = self.rotation
        d["pins"] = [p.as_dict() for p in self.pins]
        if self.extra:
            d["extra"] = self.extra
        return d


@dataclass
class NetView:
    """一个网络在拓扑表里的样子。"""

    net: str
    pins: list[str] = field(default_factory=list)   # "U1.SDA" 形式
    designators: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"net": self.net, "pinCount": len(self.pins),
                "pins": self.pins, "designators": self.designators}


class ElectricalGraph:
    """电气上下文：器件画像 + 网络拓扑，双向可查。"""

    def __init__(self, components: list[ComponentView], nets: dict[str, NetView],
                 meta: dict | None = None) -> None:
        self.components = components
        self.nets = nets
        self.meta = meta or {}

    # -- 查询 ------------------------------------------------------
    def by_designator(self, designator: str) -> ComponentView | None:
        for c in self.components:
            if c.designator == designator:
                return c
        return None

    def pins_of(self, designator: str) -> list[PinView]:
        c = self.by_designator(designator)
        return c.pins if c else []

    def pin(self, designator: str, pin_number: str) -> PinView | None:
        for p in self.pins_of(designator):
            if p.pinNumber == pin_number:
                return p
        return None

    def net(self, name: str) -> NetView | None:
        return self.nets.get(name)

    def nets_of(self, designator: str) -> set[str]:
        return {p.net for p in self.pins_of(designator) if p.net}

    # -- 序列化 ----------------------------------------------------
    def as_dict(self, *, include_coords: bool = True,
                include_empty_nets: bool = False) -> dict:
        """压缩后的电气上下文，可直接塞进 Prompt。

        Args:
            include_coords: 是否保留引脚 x/y/side（几何推理时需要，纯电气推理可关掉再省 30%）。
            include_empty_nets: 是否保留没有任何网络的悬空引脚所构成的空网。
        """
        comps = []
        for c in self.components:
            d = c.as_dict()
            if not include_coords:
                for p in d["pins"]:
                    p.pop("x", None)
                    p.pop("y", None)
                    p.pop("side", None)
            comps.append(d)

        nets = []
        for name, nv in self.nets.items():
            if not include_empty_nets and not nv.pins:
                continue
            nets.append(nv.as_dict())
        nets.sort(key=lambda x: (-x["pinCount"], x["net"]))

        return {
            "meta": self.meta,
            "summary": {
                "componentCount": len(comps),
                "netCount": len(nets),
                "pinCount": sum(len(c["pins"]) for c in comps),
                "danglingPinCount": sum(1 for c in comps for p in c["pins"] if not p.get("net")),
            },
            "components": comps,
            "nets": nets,
        }

    def to_prompt_text(self) -> str:
        """紧凑的纯文本形态，比 JSON 再省一层 Token（给不支持结构化输入的模型用）。"""
        lines = []
        for c in self.components:
            head = f"{c.designator}\t{c.name or '?'}"
            if c.value:
                head += f"\t{c.value}"
            if c.lcsc:
                head += f"\t{c.lcsc}"
            if c.footprint:
                head += f"\t{c.footprint}"
            lines.append(head)
            for p in c.pins:
                lines.append(f"  {p.pinNumber}/{p.pinName}\t->\t{p.net or '(NC)'}")
        lines.append("")
        lines.append("# NET-CENTRIC")
        for name, nv in sorted(self.nets.items(), key=lambda kv: (-len(kv[1].pins), kv[0])):
            lines.append(f"{name}\t{','.join(nv.pins)}")
        return "\n".join(lines)


def _prop_value(component: dict, key: str) -> str | None:
    prop = component.get("otherProperty") or {}
    val = prop.get(key)
    return str(val) if val not in (None, "") else None


def build_graph(sch_read: dict, *, include_coords: bool = True) -> ElectricalGraph:
    """从 `AgentToolkit.sch_read()` 的原始输出构建电气图。

    合并两路数据源，各取所长：
        - `components`（画布 API）：给出器件位号 / 型号 / 引脚几何
        - `netlist.rows`（网表）：给出权威的「引脚 -> 网络」映射

    网表优先：画布 API 的引脚对象不带 net 字段，只有网表才知道连通关系。
    """
    # 1) 引脚 -> 网络：以网表为准
    pin_net: dict[tuple[str, str], str] = {}
    for row in (sch_read.get("netlist") or {}).get("rows", []):
        des = row.get("designator")
        num = row.get("pinNumber")
        net = row.get("net")
        if des and num:
            pin_net[(des, str(num))] = net or ""

    # 2) 器件画像
    components: list[ComponentView] = []
    for c in sch_read.get("components", []):
        des = c.get("designator")
        if not des:
            continue
        extra: dict[str, str] = {}
        prop = c.get("otherProperty") or {}
        for src, dst in _KEEP_PROPS.items():
            val = prop.get(src)
            # value/lcsc/mpn 已经提升为顶层字段，extra 里只留其余降额相关属性
            if val not in (None, "") and dst not in ("value", "lcsc", "mpn"):
                extra[dst] = str(val)

        pins: list[PinView] = []
        for p in c.get("pins", []):
            if "error" in p:
                continue
            num = str(p.get("pinNumber", ""))
            pins.append(PinView(
                pinNumber=num,
                pinName=p.get("pinName") or "",
                net=pin_net.get((des, num)) or None,
                x=p.get("x") if include_coords else None,
                y=p.get("y") if include_coords else None,
                side=p.get("side"),
            ))

        components.append(ComponentView(
            designator=des,
            primitive_id=c.get("primitiveId", ""),
            name=c.get("componentName") or _prop_value(c, "Device"),
            value=c.get("value") or _prop_value(c, "Value"),
            lcsc=c.get("lcsc") or _prop_value(c, "Supplier Part"),
            mpn=c.get("manufacturerPart") or _prop_value(c, "Manufacturer Part"),
            footprint=c.get("footprint"),
            x=c.get("x") if include_coords else None,
            y=c.get("y") if include_coords else None,
            rotation=c.get("rotation"),
            pins=pins,
            extra=extra,
        ))

    # 3) 网络拓扑：net -> 引脚引用
    nets: dict[str, NetView] = {}
    for c in components:
        for p in c.pins:
            if not p.net:
                continue
            nv = nets.setdefault(p.net, NetView(net=p.net))
            nv.pins.append(p.ref(c.designator))
            if c.designator not in nv.designators:
                nv.designators.append(c.designator)

    meta = {
        "source": "lce_specguard.graph.build_graph",
        "netlistPinRows": (sch_read.get("netlist") or {}).get("pinRowCount"),
        "netlistNets": (sch_read.get("netlist") or {}).get("netCount"),
    }
    return ElectricalGraph(components, nets, meta)


def find_power_nets(graph: ElectricalGraph, patterns: Iterable[str] = (
    "VCC", "VDD", "3V3", "5V", "VBUS", "VBAT", "+5V", "+3V3", "VIN",
)) -> list[str]:
    """粗筛电源网络名（供上拉/去耦类检查使用）。"""
    pats = tuple(p.upper() for p in patterns)
    return sorted(n for n in graph.nets if any(p in n.upper() for p in pats))


def find_ground_nets(graph: ElectricalGraph) -> list[str]:
    return sorted(n for n in graph.nets if n.upper() in ("GND", "AGND", "DGND", "PGND", "VSS"))
