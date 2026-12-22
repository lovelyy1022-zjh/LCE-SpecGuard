# -*- coding: utf-8 -*-
"""参数化建板器：用 Source API 从零搭出真实测试工程。

为什么不用复制工程
    `copyProject` 在本环境返回 `undefined`（不可用）；直接复制磁盘 .eprj3 目录会让内部
    工程 UUID 与文档 UUID 冲突。因此 Case 2 必须**用同一套构建函数重新建一个工程**，
    这样基础拓扑 100% 一致，UUID 空间完全独立。

红线
    - 全程经 CLI `invoke` 调 Source API，绝不写磁盘 .eprj3
    - 连线前一律先 `SCH_SourcePin.getGeometry()` 取真实连接点坐标
    - 每次写入后走双等待屏障
"""

from __future__ import annotations

import sys
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parent.parent.parent
if str(WORKSPACE / "src") not in sys.path:
    sys.path.insert(0, str(WORKSPACE / "src"))

from lce_specguard import AgentToolkit, LcedaCli          # noqa: E402


# ------------------------------------------------------------------ 器件表
#
# 所有型号均已在本机系统库实测存在（lib_Device.search 返回非空）。
# 坐标按「左供电、右 MCU」的横向布局排布，避免器件重叠。

BASE_BOM: list[dict] = [
    # --- Type-C 供电模块 ---
    {"designator": "J1", "keyword": "TYPE-C-31-M-12", "x": 120, "y": 600,
     "props": {}, "role": "USB-C 母座"},
    {"designator": "R1", "keyword": "0603WAF5101T5E", "x": 260, "y": 760,
     "props": {"Value": "5.1k"}, "role": "CC1 下拉"},
    {"designator": "R2", "keyword": "0603WAF5101T5E", "x": 260, "y": 700,
     "props": {"Value": "5.1k"}, "role": "CC2 下拉"},
    {"designator": "C1", "keyword": "CL10A106KP8NNNC", "x": 400, "y": 760,
     "props": {"Value": "10uF", "Voltage Rating": "16V"}, "role": "VBUS 滤波"},

    # --- 3.3V LDO ---
    {"designator": "U1", "keyword": "AMS1117-3.3", "x": 560, "y": 600,
     "props": {}, "role": "3.3V LDO"},
    {"designator": "C2", "keyword": "0603X106K100NT", "x": 700, "y": 760,
     "props": {"Value": "10uF", "Voltage Rating": "10V"}, "role": "3V3 输出滤波"},

    # --- MCU ---
    {"designator": "U2", "keyword": "STM32F103C8T6", "x": 900, "y": 600,
     "props": {}, "role": "3.3V MCU"},
    {"designator": "C3", "keyword": "0603B104K500NT", "x": 1040, "y": 760,
     "props": {"Value": "100nF", "Voltage Rating": "16V"}, "role": "MCU 去耦"},

    # --- I2C 传感器 ---
    {"designator": "U3", "keyword": "BME280", "x": 1200, "y": 600,
     "props": {}, "role": "3.3V I2C 传感器"},
    {"designator": "R3", "keyword": "0603WAF4701T5E", "x": 1200, "y": 760,
     "props": {"Value": "4.7k"}, "role": "SDA 上拉"},
    {"designator": "R4", "keyword": "0603WAF4701T5E", "x": 1200, "y": 700,
     "props": {"Value": "4.7k"}, "role": "SCL 上拉"},
]


class CaseBuilder:
    """把一个新建的 .eprj3 工程从空壳搭成完整测试板。"""

    def __init__(self, cli: LcedaCli, session_id: str, logger=print) -> None:
        self.cli = cli
        self.session_id = session_id
        self.log = logger
        self.project_uuid = ""
        self.project_name = ""
        self.board: dict = {}
        self.tk: AgentToolkit | None = None
        self.placed: dict[str, dict] = {}
        self._used_label_points: set[tuple[float, float]] = set()

    # -- 工程生命周期 ----------------------------------------------
    def create_project(self, name: str, friendly: str) -> str:
        code = r"""
const A = __CLI__.args || {};
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
const t0 = Date.now();
while (Date.now() - t0 < 60000) {
  try { if (await eda.dmt_Project.getCurrentProjectInfo()) break; } catch (e) {}
  await sleep(400);
}
const uuid = await eda.dmt_Project.createProject(A.friendly, A.name, undefined, undefined, A.desc);
if (!uuid) throw new Error('createProject 返回 undefined');
await eda.dmt_Project.waitForReady(undefined, 60000);
await sleep(1200);
const opened = await eda.dmt_Project.openProject(uuid);
await eda.dmt_Project.waitForReady(uuid, 60000);
await sleep(1500);
const cur = await eda.dmt_Project.getCurrentProjectInfo();
return { uuid, opened, current: cur ? cur.uuid : null, name: cur ? cur.name : null };
"""
        res = self.cli.invoke(self.session_id, "case_create_project", code,
                              {"name": name, "friendly": friendly,
                               "desc": "LCE-SpecGuard test case"}, timeout_ms=420_000)
        if res["current"] != res["uuid"]:
            raise RuntimeError(f"工程未切换成功: {res}")
        self.project_uuid = res["uuid"]
        self.project_name = (res.get("name") or friendly).lstrip("/")
        self.log(f"  工程: {name}  uuid={res['uuid'][:16]}...")
        return res["uuid"]

    def create_board(self) -> dict:
        """确保工程里有一个可用的 Board，且**严格保持单 Board 结构**。

        `createProject` 在部分版本会自带一个默认 Board1；此时再 `createBoard()` 会
        多出一个 Board2，导致后续 `boot()` 可能选中空板、`sch_read` 打开错图页。
        因此这里先查已有 Board：
            - 已存在且其原理图器件数为 0 -> 直接复用
            - 已存在但已用 -> 也复用（不新建）
            - 完全没有 -> 才 createBoard()
        """
        code = r"""
const sleep = (ms) => new Promise(r => setTimeout(r, ms));
await eda.dmt_Project.waitForReady(undefined, 60000);
await sleep(800);

const countParts = async (pageUuid) => {
  const tab = await eda.dmt_EditorControl.openDocument(pageUuid);
  if (tab) await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000);
  await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
  const parts = await eda.sch_PrimitiveComponent.getAll('part');
  return Array.isArray(parts) ? parts.length : 0;
};

const pack = (b) => ({
  boardName: b.name,
  schematic: { name: b.schematic.name, uuid: b.schematic.uuid,
               pages: (b.schematic.page || []).map(p => ({ name: p.name, uuid: p.uuid })) },
  pcb: b.pcb ? { name: b.pcb.name, uuid: b.pcb.uuid } : null,
});

let boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
let chosen = null;

// 1) 优先复用已有 Board（取第一个带原理图的）
for (const b of boards) {
  if (b.schematic && (b.schematic.page || []).length) { chosen = b; break; }
}

// 2) 完全没有才新建
if (!chosen) {
  const boardName = await eda.dmt_Board.createBoard();
  if (!boardName) throw new Error('createBoard 返回 undefined');
  await eda.dmt_Project.waitForReady(undefined, 60000);
  await sleep(1200);
  boards = (await eda.dmt_Board.getAllBoardsInfo()) || [];
  chosen = boards.find(x => x.name === boardName);
  if (!chosen) throw new Error('找不到刚建的板: ' + boardName);
}

// 3) 记录当前器件数，供调用方判断是否为空板
const partCount = await countParts(chosen.schematic.page[0].uuid);
const result = pack(chosen);
result.partCount = partCount;
result.reused = true;
result.allBoards = boards.map(b => b.name);
return result;
"""
        res = self.cli.invoke(self.session_id, "case_create_board", code, timeout_ms=180_000)
        self.board = res
        pcb = res["pcb"]["name"] if res["pcb"] else "无"
        self.log(f"  Board: {res['boardName']} -> 原理图 "
                 f"{res['schematic']['name']}/{res['schematic']['pages'][0]['name']}，PCB {pcb}")
        return res

    def attach(self) -> AgentToolkit:
        """把 AgentToolkit 绑到这个新工程上。"""
        b = self.board
        tk = AgentToolkit(self.session_id, self.cli, logger=self.log)
        tk.project_id = self.project_uuid
        tk.schematic_name = b["schematic"]["name"]
        tk.page_name = b["schematic"]["pages"][0]["name"]
        tk.page_uuid = b["schematic"]["pages"][0]["uuid"]
        tk.pcb_uuid = b["pcb"]["uuid"] if b["pcb"] else ""
        self.tk = tk
        return tk

    # -- 放器件 ----------------------------------------------------
    def place_all(self, bom: list[dict] | None = None) -> dict[str, dict]:
        assert self.tk is not None
        for item in (bom or BASE_BOM):
            res = self.tk.sch_add_component(
                keyword=item["keyword"], x=item["x"], y=item["y"],
                designator=item["designator"], properties=item.get("props") or None,
            )
            res["placedX"] = item["x"]
            res["placedY"] = item["y"]
            self.placed[item["designator"]] = res
            pins = " ".join(f"p{p['pinNumber']}({p.get('pinName')},{p.get('side')},{p['x']},{p['y']})" for p in res["pins"])
            self.log(f"    {item['designator']:<4} {item['role']:<14} {pins}")
        return self.placed

    # -- 连线 ------------------------------------------------------
    def wire_pins(self, a: tuple[str, str], b: tuple[str, str], net: str) -> dict:
        """引脚 -> 引脚连线（L 形，只走水平/垂直段）。"""
        assert self.tk is not None
        pa = self.tk.resolve_pin_anchor(f"{a[0]}.{a[1]}")
        pb = self.tk.resolve_pin_anchor(f"{b[0]}.{b[1]}")
        pts = [[pa["x"], pa["y"]]]
        if pa["x"] != pb["x"] and pa["y"] != pb["y"]:
            pts.append([pb["x"], pa["y"]])
        pts.append([pb["x"], pb["y"]])
        # 去掉重复点，避免零长线段
        clean = [pts[0]]
        for p in pts[1:]:
            if p != clean[-1]:
                clean.append(p)
        return self.tk.sch_add_wire(clean, net)

    def stub_and_label(self, pin: tuple[str, str], net: str,
                       offset: tuple[float, float]) -> dict:
        """从引脚外延一段引线，末端挂网络标签（用于电源/地这类多端点网络）。

        自动避让：如果目标坐标已被占用，沿偏移方向继续外推，直到找到空位。
        否则两个不同网络的标签落到同一点会触发 PARAM_INVALID（网络冲突）。
        """
        assert self.tk is not None
        p = self.tk.resolve_pin_anchor(f"{pin[0]}.{pin[1]}")
        dx, dy = offset
        # 归一化方向，用于避让时继续外推
        step_x = 0 if dx == 0 else (1 if dx > 0 else -1)
        step_y = 0 if dy == 0 else (1 if dy > 0 else -1)
        ex, ey = p["x"] + dx, p["y"] + dy
        tries = 0
        while (ex, ey) in self._used_label_points and tries < 12:
            ex += step_x * 20 if step_x else 0
            ey += step_y * 20 if step_y else 0
            tries += 1
        self._used_label_points.add((ex, ey))
        wire = self.tk.sch_add_wire([[p["x"], p["y"]], [ex, ey]], net)
        label = self.tk.sch_add_net_label(net, ex, ey)
        return {"wire": wire, "label": label, "end": [ex, ey]}

    def label_at_pin(self, pin: tuple[str, str], net: str) -> dict:
        """直接在引脚坐标挂网络标签。"""
        assert self.tk is not None
        p = self.tk.resolve_pin_anchor(f"{pin[0]}.{pin[1]}")
        return self.tk.sch_add_net_label(net, p["x"], p["y"])

    def label_pin_outward(self, designator: str, pin_number: str, net: str,
                          stub: float = 70) -> dict:
        """按引脚在符号上的 side（getGeometry 给出）向外引线并挂网络标签。

        只用网络标签连网（同名即同网），不拉跨器件导线，避免 L 形导线
        穿过其它引脚造成短路（旧 hub 汇流法实际踩过该坑）。
        引脚不存在或 side 不是 left/right 时立即报错。
        """
        assert self.tk is not None
        dev = self.placed.get(designator)
        if not dev:
            raise RuntimeError(f"label_pin_outward: 器件 {designator} 未放置")
        match = [p for p in dev.get("pins", []) if str(p.get("pinNumber")) == str(pin_number)]
        if len(match) != 1:
            raise RuntimeError(
                f"label_pin_outward: {designator}.{pin_number} 应恰有 1 个引脚，实际 {len(match)}")
        pin = match[0]
        side = str(pin.get("side") or "").lower()
        if side == "left":
            offset = (-stub, 0)
        elif side == "right":
            offset = (stub, 0)
        else:
            raise RuntimeError(
                f"label_pin_outward: {designator}.{pin_number}({pin.get('pinName')}) "
                f"side={side!r} 不是 left/right，拒绝猜测出线方向")
        res = self.stub_and_label((designator, str(pin_number)), net, offset)
        return {"pinName": pin.get("pinName"), "side": side, **res}

    # -- 收尾 ------------------------------------------------------
    def verify(self) -> dict:
        """双屏障 + ERC + 电气上下文。"""
        assert self.tk is not None
        barriers = self.tk.barriers()
        erc = self.tk.erc_errors()
        ctx = self.tk.extract_electrical_context(include_coords=False)
        return {"barriers": barriers, "erc": erc, "context": ctx}
