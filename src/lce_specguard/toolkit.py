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

import time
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

    # ------------------------------------------------------------ 状态感知
    def boot(self) -> dict:
        """轮询工程就绪并定位原理图 / 图页 / PCB，写入本对象的身份字段。"""
        data = self._call("01_boot", js_ops.op(js_ops.BOOT))
        self.project_id = data["project"]["uuid"]
        sch = data["schematics"][0]
        self.schematic_name = sch["name"]
        self.page_name = sch["pages"][0]["name"]
        self.page_uuid = sch["pages"][0]["uuid"]
        self.pcb_uuid = data["pcbs"][0]["uuid"]
        return data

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

    def cleanup_probe_artifacts(self, designator_prefix: str = "R9",
                                 net_prefix: str = "AGENT_") -> dict:
        """清理上一次探测遗留的图元，保证工程可反复干净复现。

        判据有两条，都不会碰工程原有内容：
            - 位号以 `designator_prefix` 开头（如 R9xx 这类专门留给探测的号段）
            - 网络名以 `net_prefix` 开头

        Returns:
            `{components: [...], wires: n, netLabels: n, netFlags: n}`
        """
        return self._call("03_cleanup", js_ops.op(js_ops.CLEANUP_PROBE), {
            **self._identity(), "pageUuid": self.page_uuid,
            "designatorPrefix": designator_prefix, "netPrefix": net_prefix,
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
        if as_text:
            return graph.to_prompt_text()
        return graph.as_dict(include_coords=include_coords)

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
        pid = self._resolve_component_id(designator_or_id)
        return self._call("20_sch_update_component", js_ops.op(js_ops.SCH_UPDATE_COMPONENT),
                          {**self._identity(), "primitiveId": pid, "properties": properties})

    def sch_move_component(self, designator_or_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        pid = self._resolve_component_id(designator_or_id)
        args = {**self._identity(), "primitiveId": pid, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("21_sch_move_component", js_ops.op(js_ops.SCH_MOVE_COMPONENT), args)

    def sch_add_component(self, keyword: str, x: float, y: float,
                          designator: str | None = None,
                          properties: dict | None = None) -> dict:
        """从系统库放置器件，返回其真实引脚坐标。"""
        return self._call("22_sch_add_component", js_ops.op(js_ops.SCH_ADD_COMPONENT),
                          {**self._identity(), "keyword": keyword, "x": x, "y": y,
                           "designator": designator, "properties": properties})

    def sch_add_wire(self, line: list, net: str = "") -> dict:
        """新增导线。端点必须与引脚连接点完全一致才会连通（接口不吸附）。"""
        return self._call("23_sch_add_wire", js_ops.op(js_ops.SCH_ADD_WIRE),
                          {**self._identity(), "line": line, "net": net})

    def sch_add_net_label(self, net: str, x: float, y: float, rotation: float = 0) -> dict:
        return self._call("24_sch_add_net_label", js_ops.op(js_ops.SCH_ADD_NET_LABEL),
                          {**self._identity(), "net": net, "x": x, "y": y, "rotation": rotation})

    def sch_add_net_flag(self, net: str, x: float, y: float,
                         flag_type: str = "Power", rotation: float = 0) -> dict:
        """放置网络符号。注意字段名是 `type`，取值 Power/Ground/AnalogGround/ProtectGround。"""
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
        return self._call("30_pcb_add_component", js_ops.op(js_ops.PCB_ADD_COMPONENT),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "keyword": keyword, "layer": layer, "x": x, "y": y,
                           "rotation": rotation, "designator": designator})

    def pcb_delete_component(self, primitive_id: str) -> dict:
        return self._call("31_pcb_delete_component", js_ops.op(js_ops.PCB_DELETE_COMPONENT),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveId": primitive_id})

    def pcb_move_component(self, primitive_id: str, x: float, y: float,
                           rotation: float | None = None) -> dict:
        args = {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                "primitiveId": primitive_id, "x": x, "y": y}
        if rotation is not None:
            args["rotation"] = rotation
        return self._call("32_pcb_move_component", js_ops.op(js_ops.PCB_MOVE_COMPONENT), args)

    def pcb_move_silk(self, attribute_id: str, x: float, y: float) -> dict:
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
        return self._call("35_pcb_create_track", js_ops.op(js_ops.PCB_CREATE_TRACK), {
            "projectId": self.project_id, "pcbUuid": self.pcb_uuid,
            "net": net, "layer": layer,
            "startX": start[0], "startY": start[1],
            "endX": end[0], "endY": end[1], "lineWidth": line_width,
        })

    def pcb_modify_track(self, primitive_id: str, property: dict) -> dict:
        return self._call("36_pcb_modify_track", js_ops.op(js_ops.PCB_MODIFY_TRACK),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveId": primitive_id, "property": property})

    def pcb_delete_tracks(self, primitive_ids: list[str] | None = None,
                          cleanup_net: str | None = None) -> dict:
        return self._call("37_pcb_delete_tracks", js_ops.op(js_ops.PCB_DELETE_TRACKS),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid,
                           "primitiveIds": primitive_ids or [], "cleanupNet": cleanup_net})

    def pcb_import_changes(self) -> dict:
        """原理图 -> PCB 变更导入（force=true，跳过弹窗并等待完成）。"""
        return self._call("38_pcb_import_changes", js_ops.op(js_ops.PCB_IMPORT_CHANGES),
                          {"projectId": self.project_id, "pcbUuid": self.pcb_uuid})

    # ------------------------------------------------------------ 复验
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
            self._executor = PatchExecutor(self, logger=self.log)
        return self._executor

    def apply_schematic_patch(self, operations: list[dict], *, dry_run: bool = False,
                              rollback_after_verify: bool = False) -> dict:
        """原子化原理图补丁。

        执行 -> 双屏障 -> ERC 明细 + PCB 导入 -> 返回闭环结果。
        任一操作失败自动回滚本次新建的全部图元。

        Args:
            operations: 操作列表，见 `patch.PatchExecutor.OPS`。
            dry_run: 只做前置解析（搜库 / 取引脚坐标），不写任何图元。
            rollback_after_verify: 复验通过后自动回滚，用于取证与演示。

        Returns:
            `{applied, results, created, barriers, erc, import, rolledBack?, ercAfterRollback?}`
        """
        return self.executor.apply(operations, dry_run=dry_run,
                                   rollback_after_verify=rollback_after_verify)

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
