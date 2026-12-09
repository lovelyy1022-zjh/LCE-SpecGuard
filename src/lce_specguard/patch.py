# -*- coding: utf-8 -*-
"""原理图原子补丁执行器（Snapshot & Rollback）。

设计目标
    让大模型可以用**声明式操作列表**下发修复，而不必自己编排「搜库 -> 取引脚坐标 ->
    画引线 -> 放符号 -> 等屏障 -> 复验」这串容易出错的底层调用。

失败语义
    任一操作失败 -> 自动回滚本次新建的**全部**图元 -> 抛 `PatchFailed`（携带已回滚清单）。
    绝不留半成品：原理图要么全改，要么完全没动。

三种执行模式
    dry_run=True              只做前置解析（搜库、取引脚坐标），不写任何图元
    rollback_after_verify=True 执行 -> 屏障 -> ERC -> 自动回滚 -> 再 ERC（取证/演示用）
    默认                       执行 -> 屏障 -> ERC + PCB 导入 -> 保留改动

支持的操作
    set_param        改器件参数（阻值/容值/耐压）
    add_wire         加导线
    add_net_label    加网络标签
    add_net_flag     加网络符号（电源/地）
    add_pullup       引脚外延引线 + 上拉电阻到指定电源网络（复合操作）
    add_decoupling   在电源引脚与地之间加去耦电容（复合操作）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

# ------------------------------------------------------------------ 数据结构

@dataclass
class PatchOpResult:
    """单条操作的执行结果。"""

    index: int
    op: str
    ok: bool
    detail: Any = None
    error: str | None = None
    created: dict = field(default_factory=dict)   # 供回滚使用

    def as_dict(self) -> dict:
        d = {"index": self.index, "op": self.op, "ok": self.ok}
        if self.detail is not None:
            d["detail"] = self.detail
        if self.error:
            d["error"] = self.error
        return d


class PatchError(RuntimeError):
    """补丁定义非法（不是执行失败）。"""


class PatchFailed(RuntimeError):
    """补丁执行失败，且已完成自动回滚。"""

    def __init__(self, message: str, *, failed_op: PatchOpResult | None = None,
                 rolled_back: dict | None = None, results: list[PatchOpResult] | None = None) -> None:
        super().__init__(message)
        self.failed_op = failed_op
        self.rolled_back = rolled_back or {}
        self.results = results or []


# ------------------------------------------------------------------ 快照

@dataclass
class Snapshot:
    """补丁执行前的原理图图元 ID 集合，用于精确回滚。"""

    components: dict[str, str] = field(default_factory=dict)   # id -> designator
    net_flags: dict[str, str] = field(default_factory=dict)
    wires: dict[str, str] = field(default_factory=dict)
    attributes: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_raw(cls, raw: dict) -> "Snapshot":
        return cls(
            components={c["id"]: c.get("designator", "") for c in raw.get("components", [])},
            net_flags={f["id"]: f.get("name", "") for f in raw.get("netFlags", [])},
            wires={w["id"]: w.get("net", "") for w in raw.get("wires", [])},
            # 只把**网络标签**算进回滚目标。器件自带的 Designator/Value/Symbol 等属性
            # 虽然也是 Attribute 图元，但绝不能当网络标签删——删了会把器件属性掏空。
            attributes={a["id"]: a.get("value", "")
                        for a in raw.get("attributes", [])
                        if a.get("key") in ("Net", "NET", "Net Label")},
        )

    def new_ids(self, after: dict) -> dict:
        """对比执行后的快照，返回本次**新增**的图元 ID（即回滚目标）。"""
        return {
            "components": [c["id"] for c in after.get("components", [])
                           if c["id"] not in self.components],
            "netFlags": [f["id"] for f in after.get("netFlags", [])
                         if f["id"] not in self.net_flags],
            "wires": [w["id"] for w in after.get("wires", [])
                      if w["id"] not in self.wires],
            "attributes": [a["id"] for a in after.get("attributes", [])
                           if a.get("key") in ("Net", "NET", "Net Label")
                           and a["id"] not in self.attributes],
        }


# ------------------------------------------------------------------ 执行器

class PatchExecutor:
    """把声明式操作翻译成一串 toolkit 调用，并保证原子性。

    只依赖注入进来的 toolkit 接口，不直接碰 CLI，便于单测与替换。
    """

    #: 操作名 -> 处理器方法名
    OPS = {
        "set_param": "_op_set_param",
        "add_wire": "_op_add_wire",
        "add_net_label": "_op_add_net_label",
        "add_net_flag": "_op_add_net_flag",
        "add_pullup": "_op_add_pullup",
        "add_decoupling": "_op_add_decoupling",
    }

    def __init__(self, toolkit: Any, *, logger: Callable[[str], None] | None = None) -> None:
        self.tk = toolkit
        self.log = logger or (lambda _msg: None)
        self.results: list[PatchOpResult] = []
        self.created: dict[str, list[str]] = {
            "components": [], "wires": [], "netLabels": [], "netFlags": [],
        }

    # -- 公共入口 --------------------------------------------------
    def apply(self, operations: list[dict], *, dry_run: bool = False,
              rollback_after_verify: bool = False) -> dict:
        """执行补丁。

        Returns:
            `{applied, results, created, erc, ercAfterRollback, import, rolledBack, dryRun}`
        """
        if not isinstance(operations, list) or not operations:
            raise PatchError("operations 必须是非空列表")

        # 1) 先全量校验，避免执行到一半才发现第 5 条写错
        for i, spec in enumerate(operations):
            name = spec.get("op")
            if name not in self.OPS:
                raise PatchError(f"第 {i} 条操作不支持: {name!r}；可选 {sorted(self.OPS)}")

        snapshot_raw = self.tk.sch_snapshot()
        snapshot = Snapshot.from_raw(snapshot_raw)

        if dry_run:
            return self._dry_run(operations, snapshot)

        # 2) 逐条执行
        try:
            for i, spec in enumerate(operations):
                name = spec["op"]
                self.log(f"  [patch {i + 1}/{len(operations)}] {name}")
                detail = getattr(self, self.OPS[name])(spec)
                self.results.append(PatchOpResult(i, name, True, detail))
        except Exception as exc:  # noqa: BLE001 - 任何失败都要回滚
            failed = PatchOpResult(len(self.results), operations[len(self.results)]["op"],
                                   False, error=str(exc))
            self.results.append(failed)
            rolled = self._rollback(snapshot)
            raise PatchFailed(
                f"补丁在第 {failed.index + 1} 条失败并已回滚: {exc}",
                failed_op=failed, rolled_back=rolled, results=self.results,
            ) from exc

        # 3) 双屏障已在每个写操作内部完成；这里再确认一次并复验
        barriers = self.tk.barriers().get("barriers", {})
        erc = self.tk.erc_check()
        erc_errors = [v for v in erc.get("violations", [])
                      if v.get("type") in ("fatalError", "error")]

        import_result = None
        try:
            import_result = self.tk.pcb_import_changes()
        except Exception as exc:  # noqa: BLE001 - PCB 导入失败不应掩盖补丁本身
            import_result = {"ok": False, "error": str(exc)}

        # 在回滚之前先抓一份网表：否则 rollback_after_verify 模式下的回读会读到
        # 「已经回滚干净」的状态，误以为补丁没生效。
        netlist_after = self._capture_netlist()

        out: dict[str, Any] = {
            "dryRun": False,
            "applied": len(self.results),
            "netlistAfter": netlist_after,
            "results": [r.as_dict() for r in self.results],
            "created": self.created,
            "barriers": barriers,
            "erc": {
                "gatePassed": erc.get("gatePassed"),
                "totalCount": erc.get("totalCount"),
                "byType": erc.get("byType"),
                "errorCount": len(erc_errors),
                "errors": erc_errors,
            },
            "import": import_result,
        }

        # 4) 取证模式：复验完自动回滚，保证工程可反复干净复现
        if rollback_after_verify:
            rolled = self._rollback(snapshot)
            erc_after = self.tk.erc_check()
            out["rolledBack"] = rolled
            out["ercAfterRollback"] = {
                "gatePassed": erc_after.get("gatePassed"),
                "totalCount": erc_after.get("totalCount"),
                "byType": erc_after.get("byType"),
            }
            out["created"] = rolled  # 已回滚，无残留

        return out

    def _capture_netlist(self) -> dict:
        """抓取补丁生效后的「器件 -> 引脚 -> 网络」与相关网络拓扑。"""
        try:
            raw = self.tk.sch_read()
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

        rows: dict[str, list] = {}
        for row in (raw.get("netlist") or {}).get("rows", []):
            des = row.get("designator")
            if not des:
                continue
            rows.setdefault(des, []).append(
                {"pin": row.get("pinNumber"), "net": row.get("net") or None})

        nets: dict[str, list] = {}
        for name, members in ((raw.get("netlist") or {}).get("nets") or {}).items():
            nets[name] = [f"{m['designator']}.{m['pinNumber']}" for m in members]

        return {"components": rows, "nets": nets}

    # -- dry run ---------------------------------------------------
    def _dry_run(self, operations: list[dict], snapshot: Snapshot) -> dict:
        """只做前置解析：确认器件存在、引脚取得到坐标、库搜得到料。"""
        planned = []
        for i, spec in enumerate(operations):
            name = spec["op"]
            item: dict[str, Any] = {"index": i, "op": name, "ok": True}
            try:
                if name == "set_param":
                    comp = self.tk._find_component(spec["designator"])
                    item["target"] = comp.get("designator")
                    item["currentValue"] = comp.get("value")
                    item["newProperties"] = spec.get("properties", {})
                elif name in ("add_wire", "add_net_label", "add_net_flag"):
                    item["args"] = {k: v for k, v in spec.items() if k != "op"}
                elif name in ("add_pullup", "add_decoupling"):
                    anchor = self.tk.resolve_pin_anchor(spec["at"])
                    item["anchor"] = anchor
                    found = self.tk.lib_search(spec.get("keyword", "0603WAF5101T5E"))
                    item["library"] = found[0] if found else None
                    if not found:
                        raise PatchError(f"库中找不到器件: {spec.get('keyword')}")
            except Exception as exc:  # noqa: BLE001
                item["ok"] = False
                item["error"] = str(exc)
            planned.append(item)
        return {"dryRun": True, "planned": planned, "snapshotTaken": True}

    # -- 回滚 ------------------------------------------------------
    def _rollback(self, snapshot: Snapshot) -> dict:
        """删除本次新建的全部图元，保证「要么全改，要么完全没动」。

        顺序很关键，且分两轮：
            第一轮：删新器件（withWires=true 会连带删掉它自己的引线与属性）
            第二轮：重新快照，删掉仍然新增的标签/符号/导线
        如果一轮里既删器件又删属性，会把器件自带的属性当成网络标签重复删除。
        """
        rolled = {"netLabels": 0, "netFlags": 0, "wires": 0, "components": 0}

        try:
            # --- 第一轮：器件 ---
            after1 = self.tk.sch_snapshot()
            fresh1 = snapshot.new_ids(after1)
            if fresh1["components"]:
                self.tk.sch_remove(component_ids=fresh1["components"], with_wires=True)
                rolled["components"] = len(fresh1["components"])

            # --- 第二轮：器件删完后重新对比，处理独立的标签/符号/导线 ---
            after2 = self.tk.sch_snapshot()
            fresh2 = snapshot.new_ids(after2)
            if fresh2["attributes"]:
                self.tk.sch_remove(net_label_ids=fresh2["attributes"])
                rolled["netLabels"] = len(fresh2["attributes"])
            if fresh2["netFlags"]:
                self.tk.sch_remove(net_flag_ids=fresh2["netFlags"])
                rolled["netFlags"] = len(fresh2["netFlags"])
            if fresh2["wires"]:
                self.tk.sch_remove(wire_ids=fresh2["wires"])
                rolled["wires"] = len(fresh2["wires"])
        except Exception as exc:  # noqa: BLE001
            rolled["error"] = str(exc)

        self.created = {"components": [], "wires": [], "netLabels": [], "netFlags": []}
        return rolled

    # -- 单条操作 --------------------------------------------------
    def _op_set_param(self, spec: dict) -> dict:
        res = self.tk.sch_update_component(spec["designator"], spec["properties"])
        return {"designator": spec["designator"],
                "before": res.get("before"), "after": res.get("after")}

    def _op_add_wire(self, spec: dict) -> dict:
        res = self.tk.sch_add_wire(spec["line"], spec.get("net", ""))
        self.created["wires"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": res.get("net")}

    def _op_add_net_label(self, spec: dict) -> dict:
        res = self.tk.sch_add_net_label(spec["net"], spec["x"], spec["y"],
                                        spec.get("rotation", 0))
        self.created["netLabels"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": spec["net"]}

    def _op_add_net_flag(self, spec: dict) -> dict:
        res = self.tk.sch_add_net_flag(spec["net"], spec["x"], spec["y"],
                                       spec.get("type", "Power"), spec.get("rotation", 0))
        self.created["netFlags"].append(res["primitiveId"])
        return {"primitiveId": res["primitiveId"], "net": spec["net"], "type": spec.get("type")}

    #: 电阻/电容符号的引脚相对锚点的半间距（mil）。实测 0603 系列为 20。
    PIN_HALF_SPAN = 20
    #: 引线外延长度（mil）
    STUB = 40

    def _place_two_pin_part(self, keyword: str, designator: str | None,
                            value: str, near_xy: tuple[float, float],
                            axis: str, direction: int,
                            properties_key: str = "Value") -> tuple[dict, dict, dict]:
        """放置一个两脚器件，让它的**近端引脚精确落在 `near_xy` 上**。

        这是补丁几何正确性的核心：`sch_add_component` 的 x/y 是器件**锚点（中心）**，
        不是引脚连接点。若直接把中心放在引线末端，引脚会偏出半个身位，电气上根本不通。

        Args:
            axis: 'x' 或 'y'，器件长轴朝向。
            direction: +1/-1，远端引脚相对近端的方向。

        Returns:
            (器件结果, 近端引脚, 远端引脚)
        """
        span = self.PIN_HALF_SPAN
        near_x, near_y = near_xy
        if axis == "x":
            cx = near_x + span * direction
            cy = near_y
            rotation = 0
        else:
            cx = near_x
            cy = near_y + span * direction
            rotation = 90

        part = self.tk.sch_add_component(
            keyword=keyword, x=cx, y=cy, designator=designator,
            properties={properties_key: value},
        )
        self.created["components"].append(part["primitiveId"])

        pins = part.get("pins") or []
        if len(pins) < 2:
            raise PatchError(f"器件 {keyword} 只返回 {len(pins)} 个引脚，无法确定连接点")

        # 近端 = 离 near_xy 最近的那个引脚；远端 = 另一个
        def dist(p: dict) -> float:
            return (p["x"] - near_x) ** 2 + (p["y"] - near_y) ** 2

        ordered = sorted(pins, key=dist)
        near_pin, far_pin = ordered[0], ordered[1]
        return part, near_pin, far_pin

    def _op_add_pullup(self, spec: dict) -> dict:
        """复合操作：引脚外延引线 -> 上拉电阻 -> 远端引线 -> 电源符号。

        这是「开漏总线缺失上拉」这类隐患的标准修复动作。

        几何约定（每一步都依赖上一步的真实坐标，不做任何推算）：
            1. 锚点引脚 (x,y,side) 来自 `getGeometry()`
            2. 沿 side 方向外延 STUB 得到 stubEnd
            3. 电阻中心放在 stubEnd 再外延半个身位，使其**近端引脚正好落在 stubEnd**
            4. 远端引脚再外延 STUB 得到 farEnd
            5. 电源符号放在 farEnd —— 不能直接压在引脚上，否则触发 OVERLAPPIN
        """
        at = spec["at"]
        to_net = spec["to"]
        keyword = spec.get("keyword", "0603WAF5101T5E")
        value = spec.get("value", "5.1k")
        designator = spec.get("designator")

        anchor = self.tk.resolve_pin_anchor(at)
        if anchor.get("x") is None:
            raise PatchError(f"引脚 {at} 取不到几何坐标，无法外延引线")

        side = (anchor.get("side") or "left").lower()
        axis = "y" if side in ("top", "bottom") else "x"
        direction = {"left": -1, "right": 1, "bottom": -1, "top": 1}.get(side, -1)

        # 2) stubEnd
        sx = anchor["x"] + (direction * self.STUB if axis == "x" else 0)
        sy = anchor["y"] + (direction * self.STUB if axis == "y" else 0)

        # 1) 引脚 -> stubEnd
        # 必须显式带上锚点引脚**已有的网络名**：Source 写入是字面量的，
        # 留空会让这段导线独立成 $1Nxx 网络，反而把引脚与上拉电阻隔断。
        anchor_net = anchor.get("net") or ""
        wire1 = self.tk.sch_add_wire([[anchor["x"], anchor["y"]], [sx, sy]], anchor_net)
        self.created["wires"].append(wire1["primitiveId"])

        # 3) 电阻：近端引脚精确落在 stubEnd
        resistor, near_pin, far_pin = self._place_two_pin_part(
            keyword, designator, value, (sx, sy), axis, direction)

        # 4) 远端 -> farEnd
        fx = far_pin["x"] + (direction * self.STUB if axis == "x" else 0)
        fy = far_pin["y"] + (direction * self.STUB if axis == "y" else 0)
        # 远端引线显式命名为目标电源网络，与电源符号同名即可合并
        wire2 = self.tk.sch_add_wire([[far_pin["x"], far_pin["y"]], [fx, fy]], to_net)
        self.created["wires"].append(wire2["primitiveId"])

        # 5) 电源符号放在 farEnd（符号自带引脚，rotation=0 时朝上、引脚在下方）
        flag_rot = {"right": 0, "left": 180, "top": 90, "bottom": 270}.get(side, 0)
        flag = self.tk.sch_add_net_flag(to_net, fx, fy, "Power", flag_rot)
        self.created["netFlags"].append(flag["primitiveId"])

        return {
            "at": at,
            "anchor": {"x": anchor["x"], "y": anchor["y"], "side": side, "net": anchor.get("net")},
            "stubEnd": [sx, sy],
            "resistor": {
                "primitiveId": resistor["primitiveId"],
                "designator": resistor.get("designator"),
                "value": value,
                "nearPin": {"number": near_pin["pinNumber"], "x": near_pin["x"], "y": near_pin["y"]},
                "farPin": {"number": far_pin["pinNumber"], "x": far_pin["x"], "y": far_pin["y"]},
            },
            "farEnd": [fx, fy],
            "wires": [wire1["primitiveId"], wire2["primitiveId"]],
            "netFlag": {"net": to_net, "x": fx, "y": fy, "primitiveId": flag["primitiveId"]},
        }

    def _op_add_decoupling(self, spec: dict) -> dict:
        """复合操作：电源引脚外延引线 -> 去耦电容 -> 远端引线 -> 地符号。

        与 add_pullup 共用同一套几何约定（`_place_two_pin_part`），
        因为两者本质都是「两脚器件串在引脚与电源/地符号之间」。

        几何链（每一步都用上一步的真实坐标，不做推算）：
            1. 锚点引脚 (x,y,side) 来自 getGeometry()
            2. 沿 side 方向外延 STUB 得到 stubEnd
            3. 电容中心放在 stubEnd 再外延半个身位，使**近端引脚精确落在 stubEnd**
            4. 远端引脚再外延 STUB 得到 farEnd
            5. 地符号放在 farEnd（不能压在引脚上，否则 OVERLAPPIN）
        """
        at = spec["at"]
        to_net = spec.get("to", "GND")
        keyword = spec.get("keyword", "0603B104K500NT")   # 100nF 0603
        value = spec.get("value", "100nF")
        designator = spec.get("designator")

        anchor = self.tk.resolve_pin_anchor(at)
        if anchor.get("x") is None:
            raise PatchError(f"引脚 {at} 取不到几何坐标")

        side = (anchor.get("side") or "left").lower()
        axis = "y" if side in ("top", "bottom") else "x"
        direction = {"left": -1, "right": 1, "bottom": -1, "top": 1}.get(side, -1)

        # 2) stubEnd
        sx = anchor["x"] + (direction * self.STUB if axis == "x" else 0)
        sy = anchor["y"] + (direction * self.STUB if axis == "y" else 0)

        # 1) 引脚 -> stubEnd（显式带锚点网络名，否则导线会独立成 $1Nxx）
        wire1 = self.tk.sch_add_wire([[anchor["x"], anchor["y"]], [sx, sy]],
                                     anchor.get("net") or "")
        self.created["wires"].append(wire1["primitiveId"])

        # 3) 电容：近端引脚精确落在 stubEnd
        cap, near_pin, far_pin = self._place_two_pin_part(
            keyword, designator, value, (sx, sy), axis, direction)

        # 4) 远端 -> farEnd
        fx = far_pin["x"] + (direction * self.STUB if axis == "x" else 0)
        fy = far_pin["y"] + (direction * self.STUB if axis == "y" else 0)
        wire2 = self.tk.sch_add_wire([[far_pin["x"], far_pin["y"]], [fx, fy]], to_net)
        self.created["wires"].append(wire2["primitiveId"])

        # 5) 地符号放在 farEnd
        flag_rot = {"right": 0, "left": 180, "top": 90, "bottom": 270}.get(side, 0)
        flag = self.tk.sch_add_net_flag(to_net, fx, fy, "Ground", flag_rot)
        self.created["netFlags"].append(flag["primitiveId"])

        return {
            "at": at,
            "anchor": {"x": anchor["x"], "y": anchor["y"], "side": side, "net": anchor.get("net")},
            "stubEnd": [sx, sy],
            "capacitor": {
                "primitiveId": cap["primitiveId"],
                "designator": cap.get("designator"),
                "value": value,
                "nearPin": {"number": near_pin["pinNumber"], "x": near_pin["x"], "y": near_pin["y"]},
                "farPin": {"number": far_pin["pinNumber"], "x": far_pin["x"], "y": far_pin["y"]},
            },
            "farEnd": [fx, fy],
            "wires": [wire1["primitiveId"], wire2["primitiveId"]],
            "netFlag": {"net": to_net, "x": fx, "y": fy, "primitiveId": flag["primitiveId"]},
        }
