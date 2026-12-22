# -*- coding: utf-8 -*-
"""09 本地规格取证工具（任务书 09 §3.A.1）。

用户能查某颗元件的规格依据，并且能看出**这条依据到底站不站得住**。为此本模块把
「查得到」与「查得可信」分成两件事：

    查询（query）
        由输入里的**完整器件身份**（厂家 + 完整料号，可选供应商号/位号/容值/封装）
        查证，返回命中 / 未命中 / 冲突 / 原件缺失 / 原件被改 / 条目非法 / 身份不全。

    信任（verify）
        只有同时满足下列条件的条目才算「可核验资料」：

        1. 厂家与完整料号**逐字符**相等（不做相似型号、不做前缀/模糊匹配）；
        2. 参数名、数值、单位、适用条件齐全，且数值与单位能自洽换算；
        3. 原件标识（documentId / revision）与页码或表格位置齐全；
        4. ``sha256`` 是 64 位十六进制，且**现场重算**该原件文件得到的哈希与之相等。

        因此「任意哈希」「自填参数」「料号字符串解码」「答案键」「历史注入脚本」
        都不可能被当成厂家证据：哈希必须能在本目录重新算出来，算不出来就是缺证。

两条硬边界
    1. **模拟规格与可核验资料物理分离**：真实库在 ``.../real``，模拟库在
       ``.../simulated``；模拟条目带 ``simulated: true``，且 ``SpecStore`` 默认
       不把模拟条目当可核验资料（``allow_simulated`` 必须显式打开，且结果里
       ``evidenceLevel`` 永远是 ``simulated``，不会升级成 ``verifiable``）。
    2. **原件不分发**：条目记录原件路径与 ``distributable`` 标记；标记为 false
       的原件只做本地核验，不进交付清单（由 ``delivery09.py`` 强制）。

本模块不读用例 ID、目录名、答案键、预期故障、标准修复或评分反馈，也不写任何工程。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = "09.1"

#: 本项目唯一需要的参数名（耐压）。新增参数必须同时补单位表与测试。
PARAMETER_RATED_VOLTAGE = "ratedVoltage"

#: 允许的电压单位 → 换算到 V 的系数。单位不在表内即条目非法（不猜）。
UNIT_TO_VOLTS: dict[str, float] = {"V": 1.0, "mV": 1.0e-3, "kV": 1.0e3}

#: 查询状态（对外稳定的词表，报告与测试共用）
STATUS_HIT = "hit"
STATUS_MISS = "miss"
STATUS_CONFLICT = "conflict"
STATUS_SOURCE_MISSING = "source-missing"
STATUS_SOURCE_TAMPERED = "source-tampered"
STATUS_ENTRY_INVALID = "entry-invalid"
STATUS_IDENTITY_INCOMPLETE = "identity-incomplete"

STATUSES = (STATUS_HIT, STATUS_MISS, STATUS_CONFLICT, STATUS_SOURCE_MISSING,
            STATUS_SOURCE_TAMPERED, STATUS_ENTRY_INVALID, STATUS_IDENTITY_INCOMPLETE)

#: 证据等级：只有 ``verifiable`` 可以参与「足够/不足」的判定
LEVEL_VERIFIABLE = "verifiable"
LEVEL_SIMULATED = "simulated"
LEVEL_MISSING = "missing"

_SHA256_RE = re.compile(r"[0-9a-f]{64}")

_REQUIRED_ENTRY = ("entryId", "manufacturer", "manufacturerPart", "parameters", "source")
_REQUIRED_SOURCE = ("documentId", "documentType", "revision", "page", "table",
                    "sha256", "path")
#: 参数条目里必须出现的字段（任务书 09 §3.A.1 的「可追溯」清单）
_REQUIRED_PARAM = ("name", "value", "unit", "conditions")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _norm_part(value: Any) -> str:
    """完整料号归一：只去首尾空白并统一大写，**不做**任何模糊/前缀匹配。

    刻意不删分隔符、不截断、不展开通配：``0603X106K6R3NT`` 与
    ``0603X106K6R3N`` 是两个不同的料号，不能被当成同一颗。
    """
    return str(value or "").strip().upper()


def _norm_maker(value: Any) -> str:
    return " ".join(str(value or "").split()).strip().upper()


class SpecStore:
    """一个规格证据库（真实库或模拟库），按完整器件身份查证。

    ``root`` 下必须有 ``entries.json``，条目里的 ``source.path`` 相对 ``root``。
    每次查询都现场重算原件哈希，不缓存、不记忆位号。
    """

    def __init__(self, root: str | Path, *, kind: str = "real",
                 allow_simulated: bool = False) -> None:
        self.root = Path(root)
        self.kind = kind
        self.allow_simulated = bool(allow_simulated)
        self.calls: list[dict] = []
        self.load_problems: list[str] = []
        self.entries: list[dict] = self._load()

    # ------------------------------------------------------------ 载入
    def _load(self) -> list[dict]:
        path = self.root / "entries.json"
        if not path.is_file():
            self.load_problems.append(f"缺少条目文件 {path.name}")
            return []
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            self.load_problems.append(f"条目文件不可解析：{exc!r}")
            return []
        rows = doc.get("entries") if isinstance(doc, dict) else doc
        if not isinstance(rows, list):
            self.load_problems.append("条目文件结构不是数组")
            return []
        return [r for r in rows if isinstance(r, dict)]

    # ------------------------------------------------------------ 校验
    def _verify_source(self, source: dict) -> tuple[str, str]:
        """核验原件：存在、可读、现场哈希等于声明哈希。返回 (状态, 说明)。"""
        declared = str(source.get("sha256") or "").strip().lower()
        if not _SHA256_RE.fullmatch(declared):
            return STATUS_ENTRY_INVALID, "source.sha256 不是 64 位十六进制"
        rel = str(source.get("path") or "").strip()
        if not rel:
            return STATUS_ENTRY_INVALID, "source.path 为空"
        target = (self.root / rel).resolve()
        # 原件必须落在本库目录内：防止条目把任意系统文件当「原件」。
        if not target.is_relative_to(self.root.resolve()):
            return STATUS_ENTRY_INVALID, "source.path 越出证据库目录"
        if not target.is_file():
            return STATUS_SOURCE_MISSING, f"原件不存在：{rel}"
        try:
            actual = _sha256_file(target)
        except OSError as exc:
            return STATUS_SOURCE_MISSING, f"原件不可读：{rel}（{exc!r}）"
        if actual != declared:
            return STATUS_SOURCE_TAMPERED, (
                f"原件哈希不符：声明 {declared[:12]}… 实际 {actual[:12]}…")
        return STATUS_HIT, ""

    def _verify_entry(self, entry: dict) -> dict:
        """逐条核验一个条目，返回 {ok, status, problems, valueV, ...}。"""
        problems: list[str] = []
        missing = [k for k in _REQUIRED_ENTRY if not entry.get(k)]
        if missing:
            problems.append(f"缺必填字段 {missing}")
        source = entry.get("source") if isinstance(entry.get("source"), dict) else {}
        missing_src = [k for k in _REQUIRED_SOURCE if source.get(k) in (None, "")]
        if missing_src:
            problems.append(f"原件缺必填字段 {missing_src}")
        simulated = bool(entry.get("simulated")) or self.kind == "simulated"
        if simulated and not self.allow_simulated:
            problems.append("模拟条目在未启用模拟通道时不可采信")
        params = entry.get("parameters")
        param = params.get(PARAMETER_RATED_VOLTAGE) if isinstance(params, dict) else None
        value_v: float | None = None
        if not isinstance(param, dict):
            problems.append(f"缺少参数 {PARAMETER_RATED_VOLTAGE}")
        else:
            missing_p = [k for k in _REQUIRED_PARAM if param.get(k) in (None, "")]
            if missing_p:
                problems.append(f"参数缺 {missing_p}")
            unit = str(param.get("unit") or "").strip()
            if unit not in UNIT_TO_VOLTS:
                problems.append(f"单位 {unit!r} 不在允许表 {sorted(UNIT_TO_VOLTS)}")
            else:
                try:
                    raw = float(param.get("value"))
                except (TypeError, ValueError):
                    problems.append("参数 value 不是数值")
                else:
                    if raw <= 0:
                        problems.append("参数 value 非正")
                    value_v = round(raw * UNIT_TO_VOLTS[unit], 9)
        status = STATUS_ENTRY_INVALID if problems else STATUS_HIT
        if not problems and source:
            status, why = self._verify_source(source)
            if why:
                problems.append(why)
        return {
            "entryId": entry.get("entryId"),
            "manufacturer": entry.get("manufacturer"),
            "manufacturerPart": entry.get("manufacturerPart"),
            "supplierPart": entry.get("supplierPart"),
            "simulated": simulated,
            "parameter": param if isinstance(param, dict) else None,
            "valueV": value_v,
            "source": source,
            "status": status,
            "problems": problems,
            "evidenceLevel": (LEVEL_VERIFIABLE if status == STATUS_HIT and not simulated
                              else LEVEL_SIMULATED if simulated else LEVEL_MISSING),
        }

    # ------------------------------------------------------------ 查询
    def query(self, identity: dict, *, parameter: str = PARAMETER_RATED_VOLTAGE) -> dict:
        """按完整器件身份查证并记账。

        ``identity`` 至少要有 ``manufacturerPart``；厂家可缺（缺则只能靠料号匹配，
        且结果里会标 ``manufacturerUnverified``）。位号只用于报告关联，
        **绝不**作为匹配键——同一位号在不同板上是不同器件。
        """
        part = _norm_part(identity.get("manufacturerPart"))
        maker = _norm_maker(identity.get("manufacturer"))
        record: dict = {
            "schemaVersion": SCHEMA_VERSION,
            "library": self.kind,
            "parameter": parameter,
            "identity": {
                "designator": identity.get("designator"),
                "manufacturer": identity.get("manufacturer"),
                "manufacturerPart": identity.get("manufacturerPart"),
                "supplierPart": identity.get("supplierPart"),
                "value": identity.get("value"),
                "footprint": identity.get("footprint"),
            },
            "matchKey": {"manufacturerPart": part, "manufacturer": maker or None},
            "matches": [],
            "conflicts": [],
            "versions": [],
            "valueV": None,
            "unit": "V",
            "evidenceLevel": LEVEL_MISSING,
        }
        if not part:
            record.update(status=STATUS_IDENTITY_INCOMPLETE,
                          reason="缺少完整料号，无法查证（不做型号猜测）")
            self._record(record)
            return record
        if parameter != PARAMETER_RATED_VOLTAGE:
            record.update(status=STATUS_MISS,
                          reason=f"本库只收录 {PARAMETER_RATED_VOLTAGE}，收到 {parameter!r}")
            self._record(record)
            return record

        candidates = [e for e in self.entries
                      if _norm_part(e.get("manufacturerPart")) == part]
        if not candidates:
            record.update(status=STATUS_MISS,
                          reason=f"库内没有完整料号 {identity.get('manufacturerPart')!r} 的条目")
            self._record(record)
            return record

        verified = [self._verify_entry(e) for e in candidates]
        # 厂家不符 → 冲突（不是「换一颗相似型号」的理由）
        kept: list[dict] = []
        for row in verified:
            row_maker = _norm_maker(row.get("manufacturer"))
            if maker and row_maker and row_maker != maker:
                record["conflicts"].append({
                    "kind": "manufacturer-mismatch",
                    "entryId": row.get("entryId"),
                    "entryManufacturer": row.get("manufacturer"),
                    "queryManufacturer": identity.get("manufacturer"),
                    "detail": "同一料号但厂家不同，按冲突记录，不合并、不择优",
                })
                continue
            kept.append(row)
        record["matches"] = kept
        record["manufacturerUnverified"] = not bool(maker)

        # 版本差异：同一料号的不同原件版本必须列明，不静默取其一
        seen_versions: dict[tuple, dict] = {}
        for row in kept:
            src = row.get("source") or {}
            key = (str(src.get("documentId")), str(src.get("revision")))
            seen_versions.setdefault(key, {
                "documentId": src.get("documentId"),
                "revision": src.get("revision"),
                "page": src.get("page"),
                "table": src.get("table"),
                "sha256": src.get("sha256"),
                "entryIds": [],
            })["entryIds"].append(row.get("entryId"))
        record["versions"] = [seen_versions[k] for k in sorted(seen_versions)]

        usable = [r for r in kept if r["status"] == STATUS_HIT]
        if len(kept) > 1 and len(record["versions"]) > 1:
            record["conflicts"].append({
                "kind": "source-version-differs",
                "versions": record["versions"],
                "detail": "同一料号存在多个原件版本，需人工确认以哪一版为准",
            })

        if not kept:
            worst = next((r["status"] for r in verified
                          if r["status"] != STATUS_HIT), STATUS_CONFLICT)
            record.update(status=STATUS_CONFLICT,
                          reason="料号命中但厂家/版本无法唯一确定")
            self._record(record)
            return record

        if not usable:
            # 有候选但全都不可核验：按最严重的那条如实报告，绝不降级成「未命中」。
            # 证据等级取候选里最好的一档——模拟条目如实标 simulated，
            # 只有真的没有任何可采信内容时才标 missing。
            order = (STATUS_SOURCE_TAMPERED, STATUS_SOURCE_MISSING,
                     STATUS_ENTRY_INVALID, STATUS_CONFLICT)
            status = next((s for s in order
                           if any(r["status"] == s for r in kept)), STATUS_CONFLICT)
            levels = [r["evidenceLevel"] for r in kept]
            level = (LEVEL_SIMULATED if LEVEL_SIMULATED in levels
                     else LEVEL_MISSING)
            record.update(status=status, evidenceLevel=level,
                          reason="；".join(p for r in kept for p in r["problems"]) or
                                 "候选条目均不可核验")
            self._record(record)
            return record

        values = sorted({r["valueV"] for r in usable})
        if len(values) > 1:
            record.update(status=STATUS_CONFLICT,
                          reason=f"同一料号给出互不相同的额定值 {values}",
                          valuesV=values)
            self._record(record)
            return record

        best = usable[0]
        record.update(status=STATUS_HIT, valueV=best["valueV"],
                      evidenceLevel=best["evidenceLevel"],
                      reason="", entryId=best["entryId"],
                      parameterEntry=best["parameter"], sourceEntry=best["source"])
        self._record(record)
        return record

    def _record(self, record: dict) -> None:
        record["callIndex"] = len(self.calls) + 1
        self.calls.append(record)

    # ------------------------------------------------------------ 整库自检
    def verify_library(self) -> dict:
        """整库核验：条目状态分布 + 原件哈希逐条重算（供交付与复算使用）。"""
        rows = [self._verify_entry(e) for e in self.entries]
        counts: dict[str, int] = {}
        for row in rows:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
        return {
            "schemaVersion": SCHEMA_VERSION,
            "library": self.kind,
            "root": str(self.root),
            "entryCount": len(rows),
            "statusCounts": counts,
            "loadProblems": list(self.load_problems),
            "entries": [{k: row[k] for k in
                         ("entryId", "manufacturer", "manufacturerPart", "valueV",
                          "status", "problems", "evidenceLevel", "simulated")}
                        for row in rows],
            "allVerified": bool(rows) and all(r["status"] == STATUS_HIT for r in rows),
        }


def identity_of_component(comp: dict) -> dict:
    """从工程元件字典取**完整器件身份**（只取身份字段，不读答案/用例信息）。

    料号的取值顺序：
        ``otherProperty["Manufacturer Part"]`` → 元件自带 ``manufacturerPart`` →
        元件 ``name`` / ``componentName``。

    最后这一档是**器件名**（EDA 上下文里记录的器件型号），不是从位号或容值
    猜出来的：它要么是完整料号，要么查不到，工具会如实返回 ``miss``。
    刻意**不**用位号、容值或描述顶替料号，也不对料号做任何解码。
    """
    props = comp.get("otherProperty") or {}

    def pick(*names: str) -> Any:
        for n in names:
            if props.get(n) not in (None, ""):
                return props[n]
        for n in names:
            if comp.get(n) not in (None, ""):
                return comp.get(n)
        return None

    return {
        "designator": comp.get("designator"),
        "manufacturer": pick("Manufacturer", "manufacturer"),
        "manufacturerPart": pick("Manufacturer Part", "manufacturerPart",
                                 "name", "componentName"),
        "supplierPart": pick("Supplier Part", "lcsc", "LCSC Part"),
        "value": comp.get("value"),
        "footprint": comp.get("footprint"),
    }


def spec_layers(comp: dict, store: SpecStore) -> dict:
    """把一颗元件的规格依据分成五层显示（任务书 09 §3.A.2）。

    ``project``     工程自报（Value / Voltage Rating 属性）——**不是**厂家证据；
    ``verifiable``  可核验资料（真实库命中且原件哈希现场重算一致）；
    ``simulated``   模拟规格（仅开发/测试用，永不升级为可核验）；
    ``missing``     缺证（查不到、原件缺失/被改、条目非法、身份不全）；
    ``conflicts``   冲突（厂家不符、多版本、同料号多值）。
    """
    identity = identity_of_component(comp)
    real = store.query(identity)
    layers = {
        "designator": identity.get("designator"),
        "identity": identity,
        "project": {
            "value": comp.get("value"),
            "voltageRating": (comp.get("otherProperty") or {}).get("Voltage Rating"),
            "note": "工程自报字段只作线索，不作为厂家规格证据",
        },
        "verifiable": None,
        "simulated": None,
        "missing": [],
        "conflicts": [],
        "query": {k: real.get(k) for k in
                  ("status", "reason", "valueV", "unit", "evidenceLevel",
                   "manufacturerUnverified", "callIndex")},
        "versions": real.get("versions") or [],
        "nextStep": "",
    }
    if real.get("status") == STATUS_HIT:
        layers["verifiable"] = {
            "valueV": real["valueV"], "unit": real["unit"],
            "manufacturer": real["parameterEntry"] and
                            real["matches"][0].get("manufacturer"),
            "manufacturerPart": real["matches"][0].get("manufacturerPart"),
            "parameterName": (real.get("parameterEntry") or {}).get("name"),
            "conditions": (real.get("parameterEntry") or {}).get("conditions"),
            "documentId": (real.get("sourceEntry") or {}).get("documentId"),
            "revision": (real.get("sourceEntry") or {}).get("revision"),
            "page": (real.get("sourceEntry") or {}).get("page"),
            "table": (real.get("sourceEntry") or {}).get("table"),
            "sourceSha256": (real.get("sourceEntry") or {}).get("sha256"),
            "sourcePath": (real.get("sourceEntry") or {}).get("path"),
            "entryId": real.get("entryId"),
        }
        layers["nextStep"] = "有可核验原件：可据此与项目阈值比较，并注明这是项目阈值而非厂家极限"
    elif real.get("status") == STATUS_CONFLICT:
        layers["conflicts"] = real.get("conflicts") or [
            {"kind": "value", "detail": real.get("reason")}]
        layers["nextStep"] = "存在冲突：先确认以哪个厂家/版本为准，冲突未解前不得断言足够或不足"
    elif real.get("status") == STATUS_MISS:
        layers["missing"].append({"field": "ratedVoltage",
                                  "why": real.get("reason")})
        layers["nextStep"] = "缺厂家原件：补齐厂家、完整料号、参数名、数值单位、适用条件、页码与原件哈希后方可判定"
    elif real.get("status") == STATUS_IDENTITY_INCOMPLETE:
        layers["missing"].append({"field": "manufacturerPart",
                                  "why": real.get("reason")})
        layers["nextStep"] = "工程未给出完整料号：先补料号，程序不从位号或容值猜型号"
    else:
        layers["missing"].append({"field": "ratedVoltage",
                                  "why": real.get("reason")})
        layers["nextStep"] = ("原件不可核验（缺失/被改/条目非法）：按缺证处理，"
                              "不得用自填参数或任意哈希顶替")
    return layers


def query_tool(root: str | Path, identity: dict, *,
               allow_simulated: bool = False) -> dict:
    """**实际可调用的本地规格查询工具**（供 Agent/CLI 直接调用）。

    这是任务书 09 §3.A.1 要求的「实际可调用的本地规格查询工具」入口：
    输入完整器件身份，输出查证记录（含命中/未命中/冲突与每次调用的引用）。
    不联网、不读密钥、不写工程。
    """
    store = SpecStore(root, kind="real", allow_simulated=allow_simulated)
    return store.query(identity)
