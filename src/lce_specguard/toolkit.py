# -*- coding: utf-8 -*-
"""确定性工具底座：把 CLI 能力封装成任何大模型都能调用的标准工具函数。

这一层是 `LCE-SpecGuard` 的**唯一执行入口**。上层（Agent Skill / Workflow / MCP Server）
只与本类交互，不直接碰 CLI，也不直接碰编辑器 API。

红线（全部由本层强制，不依赖调用方自觉）
    1. 不读写磁盘 .eprj3 —— 所有工程数据经 `invoke` 取得
    2. 写入后必走双屏障 —— 每个写方法内部都调 `barriers()`
    3. 引脚坐标只信 `getGeometry()` —— `resolve_pin_anchor()` 是唯一取坐标入口
    4. 网络符号字段名用 `type`
    5. ERC 判定解析明细 —— `erc_errors()` 过滤 fatalError/error，不看 strict 布尔门禁
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Callable

from . import js_ops
from .cli_bridge import BusinessError, CliError, LcedaCli, Session
from .graph import ElectricalGraph, build_graph
from .patch import PatchExecutor, PatchError, PatchFailed

# ------------------------------------------------------------------ 调用轨迹

@dataclass
class ToolCall:
    """一次工具调用的审计记录。"""

    step: str
    ok: bool
    duration_ms: int
    error: str | None = None

    def as_dict(self) -> dict:
        d = {"step": self.step, "ok": self.ok, "durationMs": self.duration_ms}
        if self.error:
            d["error"] = self.error
        return d


# ------------------------------------------------------------------ 主体

class AgentToolkit:
    """面向 AI Agent 的确定性工具集。

    典型用法::

        cli = LcedaCli()
        sess = cli.open_project("sandbox_demo")
        tk = AgentToolkit(sess, cli)
        tk.boot()                      # 定位工程/原理图/PCB
        ctx = tk.extract_electrical_context()
        tk.apply_schematic_patch([...])
        cli.close(sess)
    """

    def __init__(self, session: Session | str, cli: LcedaCli,
                 logger: Callable[[str], None] | None = None) -> None:
        self.session = session
        self.cli = cli
        self.log = logger or (lambda _m: None)

        self.project_id: str = ""
        self.schematic_name: str = ""
        self.page_name: str = ""
        self.page_uuid: str = ""
        self.pcb_uuid: str = ""
        self.trace: list[ToolCall] = []

        self._executor: PatchExecutor | None = None
        self.store_root = None  # 测试可注入临时事务库；默认走仓库 logs/transactions
        self._tx_active_write = False  # 执行器事务内写入口放行旗标（见 PatchExecutor.apply）

    # ------------------------------------------------------------ 内部
    def _call(self, step: str, js: str, args: dict | None = None,
              timeout_ms: int = 180_000) -> Any:
        started = time.time()
        try:
            value = self.cli.invoke(self.session, step, js, args, timeout_ms)
            elapsed = int((time.time() - started) * 1000)
            self.trace.append(ToolCall(step, True, elapsed))
            self.log(f"  [OK ] {step:<40} {elapsed:>6} ms")
            return value
        except (CliError, BusinessError) as exc:
            elapsed = int((time.time() - started) * 1000)
            self.trace.append(ToolCall(step, False, elapsed, str(exc)))
            self.log(f"  [ERR] {step:<40} {elapsed:>6} ms  <- {exc}")
            raise

    def _identity(self) -> dict:
        return {
            "projectId": self.project_id,
            "schematicName": self.schematic_name,
            "pageName": self.page_name,
        }

    def _tx_store(self):
        from .transaction import default_store_root
        return Path(getattr(self, "store_root", None) or default_store_root())

    def _assert_write_allowed(self, action: str) -> None:
        """工程级隔离（任务书03A §3）：同工程存在未解除 MANUAL_REVIEW/中断事务时，
        一切自动写入入口（直改参数/增删图元/PCB写入/导入）一律拒绝；只读不受影响。
        事务内写入由 PatchExecutor.apply 的 _tx_active_write 旗标放行（本事务恢复）。"""
        if getattr(self, "_tx_active_write", False):
            return
        from .transaction import blocking_transactions
        blockers = blocking_transactions(self._tx_store(), self._identity_full())
        if blockers:
            ids = [b.get("transactionId") for b in blockers]
            raise RuntimeError(f"工程隔离中，拒绝自动写入({action})；未解除事务: {ids}。只读诊断仍可用。")

    def _identity_full(self) -> dict:
        return {"projectId": self.project_id, "schematicName": self.schematic_name,
                "pageName": self.page_name, "pageUuid": getattr(self, "page_uuid", ""),
                "pcbUuid": getattr(self, "pcb_uuid", "")}

    # ------------------------------------------------------------ 状态感知
    def boot(self, schematic_name: str | None = None,
             page_name: str | None = None,
             boot_timeout_ms: int = 180_000) -> dict:
        """轮询工程就绪并定位原理图 / 图页 / PCB，写入本对象的身份字段。

        为什么不能盲取第一个原理图
            一个工程可能有多个 Board（`createBoard()` 每次都新增一对），
            实测 Case 1 里 `Schematic1` 是空壳、器件全在 `Schematic2`。
            盲取 `schematics[0]` 会读到空板，后续所有读写都落空。

        选择策略（按优先级）
            1. 显式传 `schematic_name` / `page_name`
            2. 自动探测：逐个 Board 统计器件数，取最多的那个
            3. 都为空则退回第一个
        """
        data = self._call("01_boot", js_ops.op(js_ops.BOOT),
                          timeout_ms=boot_timeout_ms)
        self.project_id = data["project"]["uuid"]

        if schematic_name:
            chosen = next((s for s in data["schematics"] if s["name"] == schematic_name), None)
            if chosen is None:
                raise ValueError(f"找不到原理图: {schematic_name}")
        else:
            chosen = self._pick_richest_schematic(data)

        page = next((p for p in chosen["pages"] if p["name"] == (page_name or p["name"])), None)
        if page is None:
            raise ValueError(f"原理图 {chosen['name']} 下找不到图页: {page_name}")

        self.schematic_name = chosen["name"]
        self.page_name = page["name"]
        self.page_uuid = page["uuid"]
        # PCB 与原理图同属一个 Board，按 parentBoardName 对应
        self.pcb_uuid = self._pick_pcb_for(data, chosen)
        data["selected"] = {"schematic": chosen["name"], "page": page["name"],
                            "pageUuid": page["uuid"], "pcbUuid": self.pcb_uuid}
        return data

    def _pick_richest_schematic(self, data: dict) -> dict:
        """挑器件最多的原理图（多 Board 工程里最稳的选择）。"""
        schematics = data.get("schematics") or []
        if not schematics:
            raise ValueError("工程内没有任何原理图")
        if len(schematics) == 1:
            return schematics[0]
        try:
            counts = self._call("01b_count_parts", js_ops.op(js_ops.COUNT_PARTS_PER_PAGE),
                                {"schematics": [
                                    {"name": s["name"],
                                     "pages": [{"name": p["name"], "uuid": p["uuid"]}
                                               for p in s["pages"]]}
                                    for s in schematics]})
        except Exception:  # noqa: BLE001 - 探测失败就退回第一个
            return schematics[0]
        best = max(schematics, key=lambda s: counts.get(s["name"], 0))
        if counts.get(best["name"], 0) == 0:
            return schematics[0]
        return best

    def _pick_pcb_for(self, data: dict, schematic: dict) -> str:
        """按 parentBoardName 把原理图与 PCB 对应起来。"""
        pcbs = data.get("pcbs") or []
        if not pcbs:
            return ""
        board = schematic.get("parentBoardName")
        for p in pcbs:
            if p.get("parentBoardName") == board:
                return p["uuid"]
        return pcbs[0]["uuid"]

    def barriers(self) -> dict:
        """显式执行双等待屏障（落盘 + 拓扑刷新）。"""
        return self._call("02_barriers", js_ops.op(js_ops.BARRIERS_ONLY),
                          {"projectId": self.project_id})

    def snapshot(self) -> dict:
        """原理图图元快照（补丁回滚用）。"""
        return self.sch_snapshot()

    # ------------------------------------------------------------ 读取
    def sch_read(self) -> dict:
        """读取原理图全部器件 / 引脚几何 / 导线 / 网络标签 / 网表。

        Warning:
            这是**原始全量**读取，单次响应可达 100 KB。给大模型用请改调
            `extract_electrical_context()`，它会压缩 75% 并补上网络拓扑。
        """
        return self._call("10_sch_read", js_ops.op(js_ops.SCH_READ),
                          {**self._identity(), "pageUuid": self.page_uuid},
                          timeout_ms=300_000)

    def pcb_read(self) -> dict:
        """读取 PCB 器件 / 焊盘 / 走线 / 过孔 / 板框 / 网络。"""
        return self._call("11_pcb_read", js_ops.op(js_ops.PCB_READ),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid},
                          timeout_ms=300_000)

    def sch_snapshot(self) -> dict:
        """当前原理图全部图元 ID 快照。"""
        return self._call("12_sch_snapshot", js_ops.op(js_ops.SCH_SNAPSHOT),
                          {**self._identity(), "pageUuid": self.page_uuid})

    def lib_search(self, keyword: str, items_of_page: int = 10) -> list[dict]:
        """系统库模糊搜索器件。"""
        return self._call("13_lib_search", js_ops.op(js_ops.LIB_SEARCH_DEVICE),
                          {"keyword": keyword, "itemsOfPage": items_of_page}) or []

    #: 探测专用位号号段（R9xx / C9xx / U9xx），与真实器件号段隔离
    PROBE_PREFIXES = ("R9", "C9", "U9", "L9", "D9")

    def cleanup_probe_artifacts(self, designator_prefix: str | None = None,
                                 net_prefix: str = "AGENT_") -> dict:
        """清理上一次探测遗留的图元，保证工程可反复干净复现。
        self._assert_write_allowed("cleanup_probe_artifacts")

        判据有两条，都不会碰工程原有内容：
            - 位号以 `designator_prefix` 开头（如 R9xx 这类专门留给探测的号段）
            - 网络名以 `net_prefix` 开头

        Returns:
            `{components: [...], wires: n, netLabels: n, netFlags: n}`
        """
        prefixes = ([designator_prefix] if designator_prefix
                    else list(self.PROBE_PREFIXES))
        return self._call("03_cleanup", js_ops.op(js_ops.CLEANUP_PROBE), {
            **self._identity(), "pageUuid": self.page_uuid,
            "designatorPrefixes": prefixes, "netPrefix": net_prefix,
        })

    # ------------------------------------------------------------ 电气上下文
    def extract_electrical_context(self, *, include_coords: bool = True,
                                   as_text: bool = False) -> dict | str:
        """一次性聚合「器件电气画像 + 网络拓扑表」，专为大模型上下文优化。

        与 `sch_read()` 的区别：
            - 丢掉 bodyBBox / direction / length / pinId 等渲染噪声（约 -75% Token）
            - 补上 Net-Centric 连接表（`sch_read` 没有）
            - 引脚坐标只在器件内联一次

        Args:
            include_coords: 保留引脚 x/y/side。纯电气推理可设 False 再省约 30%。
            as_text: 返回紧凑纯文本而非 JSON（给不支持结构化输入的模型）。

        Returns:
            `{meta, summary, components[], nets[]}`，或等价的纯文本。
        """
        raw = self.sch_read()
        graph = build_graph(raw, include_coords=include_coords)
        # 任务书 06 R4 整改 1：meta 只写**编辑器回读到的原始身份**。
        # 缺字段就保持缺失（None），不得用 self.project_id 等缓存补齐——
        # 否则替身返回无 identity 的读取时，缓存值会被伪装成"权威证据"。
        raw_ident = raw.get("identity") if isinstance(raw, dict) else None
        if not isinstance(raw_ident, dict):
            raw_ident = {}
        graph.meta.update({
            "projectId": raw_ident.get("projectId"),
            "pageUuid": raw_ident.get("pageUuid"),
            "schematicName": raw_ident.get("schematicName"),
            "pageName": raw_ident.get("pageName"),
            "requestedProjectId": raw_ident.get("requestedProjectId"),
            "identitySource": "sch_read.identity",
            "identityComplete": bool(raw_ident.get("projectId")
                                     and raw_ident.get("pageUuid")
                                     and raw_ident.get("schematicName")
                                     and raw_ident.get("pageName")),
        })
        if as_text:
            return graph.to_prompt_text()
        return graph.as_dict(include_coords=include_coords)

    # ------------------------------------------------------------ 现场身份
    def current_project_uuid(self) -> str | None:
        """用**编辑器接口**取当前工程 UUID（不复用请求参数、不复用缓存）。

        任务书 06 R4 整改 1：现场身份必须独立取得；取不到返回 None，
        由调用方按"身份不可核实"处理（阻断），不得回退到缓存。
        """
        data = self._call("16_current_project", js_ops.op(js_ops.CURRENT_PROJECT),
                          {"requestedProjectId": self.project_id},
                          timeout_ms=60_000)
        if not isinstance(data, dict):
            return None
        return data.get("projectId") or None

    def session_id(self) -> str:
        """本 toolkit 实际绑定的会话 id（供与登记会话交叉核对）。"""
        sess = getattr(self, "session", "")
        return str(getattr(sess, "session_id", sess) or "")

    def electrical_graph(self, **kwargs) -> ElectricalGraph:
        """返回可查询的 `ElectricalGraph` 对象（不序列化）。"""
        return build_graph(self.sch_read(), **kwargs)

    # ------------------------------------------------------------ 引脚定位
    def resolve_pin_anchor(self, at: str) -> dict:
        """把 `"U1.SDA"` 解析成该引脚的**真实几何锚点**。

        这是引脚坐标红线的唯一入口：内部只调 `sch_SourcePin.getGeometry()`，
        绝不用「器件坐标 + 封装相对坐标」推算。

        Returns:
            `{designator, pinNumber, pinName, net, x, y, side, primitiveId}`
        """
        if "." not in at:
            raise ValueError(f"引脚引用格式应为 'DESIGNATOR.PIN'，收到: {at!r}")
        designator, pin_number = at.split(".", 1)
        comp = self._find_component(designator)
        if not comp:
            raise ValueError(f"找不到器件: {designator}")

        geom = self._call("14_pin_geometry", js_ops.op(js_ops.PIN_GEOMETRY),
                          {**self._identity(), "primitiveId": comp["primitiveId"],
                           "pinNumber": pin_number})
        if not geom:
            raise ValueError(f"器件 {designator} 上找不到引脚 {pin_number}")
        return geom

    def _find_component(self, designator: str) -> dict:
        """按位号找器件（走画布 API，返回含 primitiveId 的原始记录）。"""
        comps = self._call("15_find_component", js_ops.op(js_ops.FIND_COMPONENT),
                           {**self._identity(), "pageUuid": self.page_uuid,
                            "designator": designator})
        if not comps:
            raise ValueError(f"找不到器件: {designator}")
        return comps[0]

    # ------------------------------------------------------------ 原理图写入
    def sch_update_component(self, designator_or_id: str, properties: dict) -> dict:
        """修改器件参数（Value / Tolerance / Voltage Rating ...）。"""
        self._assert_write_allowed("sch_update_component")
        pid = self._resolve_component_id(designator_or_id)
        return self._call("20_sch_update_component", js_ops.op(js_ops.SCH_UPDATE_COMPONENT),
                          {**self._identity(), "primitiveId": pid, "properties": properties})

    def sch_move_component(self, designator_or_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        self._assert_write_allowed("sch_move_component")
        pid = self._resolve_component_id(designator_or_id)
        args = {**self._identity(), "primitiveId": pid, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("21_sch_move_component", js_ops.op(js_ops.SCH_MOVE_COMPONENT), args)

    def sch_add_component(self, keyword: str, x: float, y: float,
                          designator: str | None = None,
                          properties: dict | None = None) -> dict:
        """从系统库放置器件，返回其真实引脚坐标。
        self._assert_write_allowed("sch_add_component")

        designator 允许为空（由编辑器自动编号）：模型输出经常省略该字段，
        传 null 会被编辑器判 PARAM_INVALID，故统一转成字符串或不传。
        """
        args: dict = {**self._identity(), "keyword": keyword, "x": x, "y": y,
                      "properties": properties}
        if designator:
            args["designator"] = str(designator)
        return self._call("22_sch_add_component", js_ops.op(js_ops.SCH_ADD_COMPONENT), args)

    def sch_add_wire(self, line: list, net: str = "") -> dict:
        """新增导线。端点必须与引脚连接点完全一致才会连通（接口不吸附）。"""
        self._assert_write_allowed("sch_add_wire")
        return self._call("23_sch_add_wire", js_ops.op(js_ops.SCH_ADD_WIRE),
                          {**self._identity(), "line": line, "net": net})

    def sch_add_net_label(self, net: str, x: float, y: float, rotation: float = 0) -> dict:
        self._assert_write_allowed("sch_add_net_label")
        return self._call("24_sch_add_net_label", js_ops.op(js_ops.SCH_ADD_NET_LABEL),
                          {**self._identity(), "net": net, "x": x, "y": y, "rotation": rotation})

    def sch_add_net_flag(self, net: str, x: float, y: float,
                         flag_type: str = "Power", rotation: float = 0) -> dict:
        """放置网络符号。注意字段名是 `type`，取值 Power/Ground/AnalogGround/ProtectGround。"""
        self._assert_write_allowed("sch_add_net_flag")
        return self._call("25_sch_add_net_flag", js_ops.op(js_ops.SCH_ADD_NET_FLAG),
                          {**self._identity(), "type": flag_type, "net": net,
                           "x": x, "y": y, "rotation": rotation})

    def sch_remove(self, component_id: str | None = None,
                   component_ids: list[str] | None = None,
                   wire_ids: list[str] | None = None,
                   net_label_ids: list[str] | None = None,
                   net_flag_ids: list[str] | None = None,
                   with_wires: bool = True) -> dict:
        """删除原理图图元。
        self._assert_write_allowed("sch_remove")

        删除顺序由 JS 侧强制：标签/符号 -> 导线 -> 器件。
        支持 `component_ids` 批量删除（补丁回滚用）。
        """
        ids = list(component_ids or [])
        if component_id and component_id not in ids:
            ids.insert(0, component_id)
        if not ids:
            return self._call("26_sch_remove", js_ops.op(js_ops.SCH_REMOVE), {
                **self._identity(), "wireIds": wire_ids or [],
                "netLabelIds": net_label_ids or [], "netFlagIds": net_flag_ids or [],
                "withWires": with_wires,
            })
        # 逐个删器件，聚合成一个结果
        out: dict = {"components": []}
        for cid in ids:
            out["components"].append(self._call(
                "26_sch_remove", js_ops.op(js_ops.SCH_REMOVE), {
                    **self._identity(), "componentId": cid,
                    "wireIds": wire_ids or [], "netLabelIds": net_label_ids or [],
                    "netFlagIds": net_flag_ids or [], "withWires": with_wires,
                }))
            wire_ids, net_label_ids, net_flag_ids = [], [], []   # 只随第一个器件删一次
        return out

    def _resolve_component_id(self, designator_or_id: str) -> str:
        """允许调用方传位号或 primitiveId。"""
        if len(designator_or_id) >= 16 and "-" not in designator_or_id and not designator_or_id[0].isalpha():
            return designator_or_id
        try:
            return self._find_component(designator_or_id)["primitiveId"]
        except ValueError:
            return designator_or_id   # 本身就是 primitiveId

    # ------------------------------------------------------------ PCB 写入
    def pcb_add_component(self, keyword: str, layer: int, x: float, y: float,
                          rotation: float = 0, designator: str | None = None) -> dict:
        self._assert_write_allowed("pcb_add_component")
        return self._call("30_pcb_add_component", js_ops.op(js_ops.PCB_ADD_COMPONENT),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "keyword": keyword, "layer": layer, "x": x, "y": y,
                           "rotation": rotation, "designator": designator})

    def pcb_delete_component(self, primitive_id: str) -> dict:
        self._assert_write_allowed("pcb_delete_component")
        return self._call("31_pcb_delete_component", js_ops.op(js_ops.PCB_DELETE_COMPONENT),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveId": primitive_id})

    def pcb_move_component(self, primitive_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        self._assert_write_allowed("pcb_move_component")
        args = {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                "primitiveId": primitive_id, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("32_pcb_move_component", js_ops.op(js_ops.PCB_MOVE_COMPONENT), args)

    def pcb_move_silk(self, attribute_id: str, x: float, y: float) -> dict:
        self._assert_write_allowed("pcb_move_silk")
        return self._call("33_pcb_move_silk", js_ops.op(js_ops.PCB_MOVE_SILK),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "attributeId": attribute_id, "x": x, "y": y})

    def pcb_find_silk(self, designator: str) -> dict:
        return self._call("34_pcb_find_silk", js_ops.op(js_ops.FIND_SILK),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "designator": designator})

    def pcb_create_track(self, net: str, layer: int, start: tuple, end: tuple,
                         line_width: float = 10) -> dict:
        """新建走线。必须走位置参数——对象参数会被判为「坐标必须是有限数值」。"""
        self._assert_write_allowed("pcb_create_track")
        return self._call("35_pcb_create_track", js_ops.op(js_ops.PCB_CREATE_TRACK), {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "net": net, "layer": layer,
            "startX": start[0], "startY": start[1],
            "endX": end[0], "endY": end[1], "lineWidth": line_width,
        })

    def pcb_modify_track(self, primitive_id: str, property: dict) -> dict:
        self._assert_write_allowed("pcb_modify_track")
        return self._call("36_pcb_modify_track", js_ops.op(js_ops.PCB_MODIFY_TRACK),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveId": primitive_id, "property": property})

    def pcb_delete_tracks(self, primitive_ids: list[str] | None = None,
                          cleanup_net: str | None = None) -> dict:
        self._assert_write_allowed("pcb_delete_tracks")
        return self._call("37_pcb_delete_tracks", js_ops.op(js_ops.PCB_DELETE_TRACKS),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveIds": primitive_ids or [], "cleanupNet": cleanup_net})

    def capture_pcb_baseline(self, verified_by_transaction: str | None = None) -> str:
        """在显式同步前捕获 PCB 基线指纹并绑定到票据（任务书04 B2）。

        同步时若当前 PCB 指纹与此基线不一致（外部修改），拒绝同步且不消费票据。
        """
        from .snapshot import normalize_baseline, normalize_pcb
        from .transaction import ticket_dir, update_ticket_fields, validate_pcb_ticket
        store = self._tx_store()
        try:
            current_fp = normalize_baseline(self.sch_read(), self._identity_full()).get("fingerprint")
        except Exception:
            current_fp = None
        tx, reason = validate_pcb_ticket(store, verified_by_transaction, self._identity_full(), current_fp)
        if tx is None:
            raise RuntimeError(f"PCB 基线捕获被拒绝：{reason}")
        baseline = normalize_pcb(self.pcb_read(), self._identity_full())
        update_ticket_fields(store, verified_by_transaction, {"pcbBaselineFingerprint": baseline.get("fingerprint")})
        d = ticket_dir(store, verified_by_transaction)
        d.mkdir(parents=True, exist_ok=True)
        (d / "pcb_baseline.json").write_text(json.dumps(baseline, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
        return baseline.get("fingerprint")

    def pcb_import_changes(self, verified_by_transaction: str | None = None) -> dict:
        """显式同步入口（原子并发锁）：同票据同时校验窗口内只允许一个请求进入导入。

        锁为票据目录下的 O_EXCL 原子创建文件（含随机令牌），第二个并发请求直接拒绝；
        锁在 finally 核对令牌后释放。顺序重复请求由票据消费校验拒绝（双重防线）。
        """
        import os as _os
        import uuid as _uuid
        from .transaction import ticket_dir
        if not verified_by_transaction:
            return self._pcb_import_impl(verified_by_transaction)
        store = self._tx_store()
        d = ticket_dir(store, verified_by_transaction)
        d.mkdir(parents=True, exist_ok=True)
        lock_path = d / "sync.lock"
        token = _uuid.uuid4().hex
        try:
            fd = _os.open(str(lock_path), _os.O_CREAT | _os.O_EXCL | _os.O_WRONLY)
        except FileExistsError:
            raise RuntimeError("PCB 同步并发被拒绝：同票据已有同步在进行中（原子锁占用），禁止重复导入")
        try:
            _os.write(fd, token.encode())
            _os.close(fd)
            return self._pcb_import_impl(verified_by_transaction)
        finally:
            try:
                if lock_path.read_text(encoding="utf-8").strip() == token:
                    lock_path.unlink()
            except Exception:  # noqa: BLE001
                pass

    def _pcb_import_impl(self, verified_by_transaction: str | None = None) -> dict:
        """显式原理图 -> PCB 同步（任务书04阶段B：独立于普通原理图提交）。

        流程：票据校验 → PCB 基线复查 → 标记 syncUnknown → 导入恰一次 →
        响应三分类（03B）→ success 时回读 PCB 并核对期望差异+DRC 差异才算同步已核验；
        任一未知/失败/不符保留现场并隔离工程。完整双端原子回滚留后续。
        """
        from .snapshot import diff_pcb, normalize_baseline, normalize_pcb
        from .transaction import (create_isolation_record, mark_pcb_sync, ticket_dir,
                                  validate_pcb_ticket)
        from .verification import check_expected_pcb_changes, diff_drc, parse_pcb_sync_response
        store = self._tx_store()
        try:
            current_fp = normalize_baseline(self.sch_read(), self._identity_full()).get("fingerprint")
        except Exception:  # noqa: BLE001
            current_fp = None
        tx, reason = validate_pcb_ticket(store, verified_by_transaction, self._identity_full(), current_fp)
        if tx is None:
            raise RuntimeError(f"PCB 导入被拒绝：{reason}")
        ticket = verified_by_transaction
        # PCB 基线复查（外部修改防覆盖；未捕获基线时以当前为基线并落盘）
        try:
            pcb_before = normalize_pcb(self.pcb_read(), self._identity_full())
        except Exception as exc:  # noqa: BLE001 - 同步前拒绝，证明未写入
            raise RuntimeError(f"PCB 同步前回读失败，拒绝同步（未发生导入）：{exc}") from exc
        stored_fp = tx.get("pcbBaselineFingerprint")
        if stored_fp and stored_fp != pcb_before.get("fingerprint"):
            raise RuntimeError("PCB 同步被拒绝：当前 PCB 指纹与票据基线不一致（外部修改或基线过期），未发生导入")
        try:
            drc_before_raw = self.drc_check()
        except Exception:  # noqa: BLE001 - DRC 不可用只记录，差异判未知在核验阶段处理
            drc_before_raw = None
        mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp, sync_unknown=True,
                      extra={"pcbFingerprintBefore": pcb_before.get("fingerprint")})
        try:
            out = self._call("38_pcb_import_changes", js_ops.op(js_ops.PCB_IMPORT_CHANGES),
                             {"projectId": self.project_id, "pcbUuid": self.pcb_uuid})
        except Exception as exc:  # noqa: BLE001
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, error=str(exc), response=None,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint")})
            create_isolation_record(store, self._identity_full(),
                                    f"显式PCB同步调用异常/结果未知 ticket={ticket}: {exc}", ticket)
            raise RuntimeError(f"PCB 同步调用异常，结果未知，已隔离工程待人工确认：{exc}") from exc
        cls, why = parse_pcb_sync_response(out)
        if cls == "failed":
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, failed=True, error=why, response=out,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint")})
            create_isolation_record(store, self._identity_full(),
                                    f"显式PCB同步失败且最终状态未确认 ticket={ticket}: {why} 响应={out!r}", ticket)
            raise RuntimeError(f"PCB 同步失败且工程最终状态未确认（未记为成功，已隔离，票据作废）：{why} 响应={out!r}")
        if cls == "unknown":
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, error=why, response=out,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint")})
            create_isolation_record(store, self._identity_full(),
                                    f"显式PCB同步结果未知 ticket={ticket}: {why} 响应={out!r}", ticket)
            raise RuntimeError(f"PCB 同步结果未知（未记为成功，已隔离工程）：{why} 响应={out!r}")
        # success 响应：回读核验（同步调用成功 ≠ 同步结果正确）
        evidence: dict = {"ticket": ticket, "response": out, "pcbFingerprintBefore": pcb_before.get("fingerprint")}
        try:
            pcb_after = normalize_pcb(self.pcb_read(), self._identity_full())
        except Exception as exc:  # noqa: BLE001
            evidence["pcbReadAfterError"] = str(exc)
            self._save_pcb_evidence(store, ticket, evidence)
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, error=f"同步后PCB回读失败: {exc}", response=out,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint")})
            create_isolation_record(store, self._identity_full(),
                                    f"同步后PCB回读失败 ticket={ticket}: {exc}", ticket)
            raise RuntimeError(f"PCB 同步后回读失败，结果未知已隔离：{exc}") from exc
        evidence["pcbFingerprintAfter"] = pcb_after.get("fingerprint")
        pdiff = diff_pcb(pcb_before, pcb_after)
        evidence["pcbDiff"] = pdiff
        # 期望差异：由票据的原理图前后基线推导
        sch_before, sch_after = self._load_ticket_schematic_baselines(store, ticket)
        exp = check_expected_pcb_changes(sch_before, sch_after, pcb_before, pcb_after, pdiff)
        evidence["expectedPcbChanges"] = exp
        try:
            drc_after_raw = self.drc_check()
        except Exception:
            drc_after_raw = None
        evidence["drcDiff"] = diff_drc(drc_before_raw, drc_after_raw)
        if not self._save_pcb_evidence(store, ticket, evidence):
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, error="同步证据文件落盘失败，无法发布已核验成功", response=out,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint"),
                                 "pcbFingerprintAfter": pcb_after.get("fingerprint"), "syncVerified": None,
                                 "evidencePersistFailed": True})
            create_isolation_record(store, self._identity_full(),
                                    f"同步证据落盘失败 ticket={ticket}（现场保留，禁止冒充已核验）", ticket)
            raise RuntimeError("同步证据文件落盘失败：不发布已核验成功，已隔离待人工确认")
        if exp.get("passed") is not True or not exp.get("padMappingAvailable"):
            why2 = "PCB实际差异与期望不符" if exp.get("passed") is not True else "PCB焊盘映射不可用，结果未知"
            mark_pcb_sync(store, ticket, imported=False, fingerprint=current_fp,
                          sync_unknown=True, error=why2, response=out,
                          extra={"pcbFingerprintBefore": pcb_before.get("fingerprint"),
                                 "pcbFingerprintAfter": pcb_after.get("fingerprint"), "syncVerified": None})
            create_isolation_record(store, self._identity_full(),
                                    f"同步后核验未通过 ticket={ticket}: {why2} {exp.get('details')}", ticket)
            raise RuntimeError(f"PCB 同步调用成功但结果核验未通过（{why2}），已隔离待人工确认")
        mark_pcb_sync(store, ticket, imported=True, fingerprint=current_fp,
                      sync_unknown=False, response=out,
                      extra={"pcbFingerprintBefore": pcb_before.get("fingerprint"),
                             "pcbFingerprintAfter": pcb_after.get("fingerprint"), "syncVerified": True,
                             "drcNewCount": len((evidence["drcDiff"] or {}).get("new") or [])})
        return out

    def _save_pcb_evidence(self, store, ticket, evidence) -> bool:
        """落盘同步证据；失败返回 False（调用方不得据此发布已核验成功）。"""
        try:
            from .transaction import ticket_dir
            d = ticket_dir(store, ticket)
            d.mkdir(parents=True, exist_ok=True)
            (d / "pcb_sync.json").write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
            return True
        except Exception:  # noqa: BLE001
            return False

    def _load_ticket_schematic_baselines(self, store, ticket):
        from .transaction import ticket_dir
        d = ticket_dir(store, ticket)
        def load(name):
            f = d / name
            return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else None
        return load("snapshot_before.json"), load("snapshot_after.json")
    def erc_check(self) -> dict:
        """原理图 ERC。返回明细数组的解析结果。"""
        return self._call("40_erc_check", js_ops.op(js_ops.ERC),
                          {"projectId": self.project_id, "pageUuid": self.page_uuid},
                          timeout_ms=300_000)

    def erc_errors(self) -> dict:
        """**按红线解析 ERC 明细**：只统计 fatalError / error，不信 strict 布尔门禁。

        `sch_Drc.check(strict=True)` 会把 warning 也算作不通过，
        所以「门禁 false 但 0 个 error」是完全正常的情况（实测 555 呼吸灯板就是这样）。
        """
        raw = self.erc_check()
        errs = [v for v in raw.get("violations", [])
                if v.get("type") in ("fatalError", "error")]
        warns = [v for v in raw.get("violations", []) if v.get("type") == "warn"]
        return {
            "passed": len(errs) == 0,
            "errorCount": len(errs),
            "warningCount": len(warns),
            "errors": errs,
            "warnings": warns,
            "rawGate": raw.get("gatePassed"),
        }

    def drc_check(self) -> dict:
        return self._call("41_drc_check", js_ops.op(js_ops.DRC),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid},
                          timeout_ms=300_000)

    # ------------------------------------------------------------ 补丁
    @property
    def executor(self) -> PatchExecutor:
        if self._executor is None:
            self._executor = PatchExecutor(self, logger=self.log, store_root=getattr(self, "store_root", None))
        return self._executor

    def apply_schematic_patch(self, operations: list[dict], *, dry_run: bool = False,
                              rollback_after_verify: bool = False,
                              semantic_targets: list | None = None) -> dict:
        """事务化原理图补丁（任务书 03）。

        预检零写入 -> 基线快照 -> 执行 -> ERC/网表/预期变化复验 -> VERIFIED 后才允许
        PCB 导入（演示回滚模式永不导入）；任一失败进入独立回滚核验，无法确认恢复时
        MANUAL_REVIEW 并隔离该工程后续自动写入。返回统一事务结构，兼容旧字段。
        """
        return self.executor.apply(operations, dry_run=dry_run,
                                   rollback_after_verify=rollback_after_verify,
                                   semantic_targets=semantic_targets)

    # ------------------------------------------------------------ 报告
    def trace_summary(self) -> dict:
        total = len(self.trace)
        failed = [t for t in self.trace if not t.ok]
        return {
            "calls": total,
            "failed": len(failed),
            "totalMs": sum(t.duration_ms for t in self.trace),
            "failures": [t.as_dict() for t in failed],
        }
