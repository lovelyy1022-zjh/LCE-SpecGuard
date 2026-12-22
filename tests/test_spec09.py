"""09 A 项：本地规格取证工具与证据信任边界（任务书 09 §3.A）。

覆盖
    1. 由**完整器件身份**查证：命中 / 未命中 / 冲突 / 原件缺失 / 原件被改 /
       条目非法 / 身份不全，七种状态都有用例；
    2. 同位号换型号、不同位号同型号、同系列近似型号、来源缺失/篡改、冲突、
       单位变化、反接脚号、混合多电容、恰好达标、额定偏低、达标、未知；
    3. 5 V 轨用模拟 6.3 V、7.5 V、10 V、空值对照；
    4. 模拟材料与可核验资料**物理分离**且默认不采信；
    5. 禁止自填参数/相似型号/料号解码/答案键/任意哈希冒充厂家证据；
    6. 项目降额 1.5，等于阈值算满足；项目阈值不得称为厂家极限。
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1] / "09_agent"
sys.path.insert(0, str(ROOT.parent / "src"))

from lce_specguard09 import facts09 as f09  # noqa: E402
from lce_specguard09 import spec_store as ss  # noqa: E402

REAL_LIB = ROOT / "evidence09" / "spec" / "real"
SIM_LIB = ROOT / "evidence09" / "spec" / "simulated"


# ---------------------------------------------------------------- 夹具

def make_library(tmp_path: Path, entries: list[dict], *,
                 originals: dict[str, bytes] | None = None) -> Path:
    """在临时目录造一个证据库：originals 里的字节按声明哈希落盘。"""
    import hashlib
    root = tmp_path / "lib"
    (root / "originals").mkdir(parents=True)
    for name, data in (originals or {}).items():
        (root / "originals" / name).write_bytes(data)
    rows = []
    for e in entries:
        row = json.loads(json.dumps(e))
        src = row.setdefault("source", {})
        src.setdefault("documentId", "DOC-1")
        src.setdefault("documentType", "manufacturer-datasheet")
        src.setdefault("revision", "rev-1")
        src.setdefault("page", "12")
        src.setdefault("table", "Table 7 · Ratings")
        src.setdefault("path", "originals/doc.txt")
        if src.get("sha256") is None:
            target = root / src["path"]
            src["sha256"] = (hashlib.sha256(target.read_bytes()).hexdigest()
                             if target.is_file() else "0" * 64)
        rows.append(row)
    (root / "entries.json").write_text(
        json.dumps({"entries": rows}, ensure_ascii=False), encoding="utf-8")
    return root


def entry(part: str = "PART-A", maker: str = "MAKER-A", value: float = 10.0,
          unit: str = "V", **kw) -> dict:
    row = {
        "entryId": f"E-{part}",
        "manufacturer": maker,
        "manufacturerPart": part,
        "simulated": False,
        "parameters": {"ratedVoltage": {
            "name": "Rated Voltage", "value": value, "unit": unit,
            "conditions": "25 °C, DC"}},
        "source": {},
    }
    row.update(kw)
    return row


# ---------------------------------------------------------------- 真实库

@pytest.mark.skipif(not (REAL_LIB/"originals/samsung_CL10A106KP8NNN_product_page.txt").is_file(), reason="local manufacturer excerpt required")
def test_real_library_has_verified_manufacturer_entry():
    """真实库至少有一条可核验厂家原件，且现场重算哈希一致。"""
    store = ss.SpecStore(REAL_LIB, kind="real")
    lib = store.verify_library()
    assert lib["entryCount"] >= 1
    assert lib["allVerified"] is True, lib
    assert lib["statusCounts"].get("hit") == lib["entryCount"]


@pytest.mark.skipif(not (REAL_LIB/"originals/samsung_CL10A106KP8NNN_product_page.txt").is_file(), reason="local manufacturer excerpt required")
def test_real_lookup_by_complete_identity_hits():
    store = ss.SpecStore(REAL_LIB, kind="real")
    got = store.query({"designator": "C1",
                       "manufacturer": "Samsung Electro-Mechanics",
                       "manufacturerPart": "CL10A106KP8NNNC"})
    assert got["status"] == ss.STATUS_HIT
    assert got["valueV"] == 10.0 and got["unit"] == "V"
    assert got["evidenceLevel"] == ss.LEVEL_VERIFIABLE
    # 可追溯字段必须齐全（厂家/料号/参数/条件/原件/页码/哈希）
    ver = got["parameterEntry"]
    src = got["sourceEntry"]
    assert ver["name"] and ver["conditions"]
    assert src["documentId"] and src["page"] and src["table"]
    assert len(src["sha256"]) == 64


def test_lookup_is_recorded_for_every_call():
    """每次调用都记账（含未命中），报告可逐项溯源。"""
    store = ss.SpecStore(REAL_LIB, kind="real")
    store.query({"manufacturerPart": "CL10A106KP8NNNC"})
    store.query({"manufacturerPart": "NO-SUCH-PART"})
    assert len(store.calls) == 2
    assert [c["callIndex"] for c in store.calls] == [1, 2]
    assert store.calls[1]["status"] == ss.STATUS_MISS


# ---------------------------------------------------------------- 七种状态

def test_miss_for_unknown_part_number(tmp_path):
    root = make_library(tmp_path, [entry("PART-A")], originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-B"})
    assert got["status"] == ss.STATUS_MISS
    assert got["valueV"] is None


def test_similar_part_number_is_not_accepted(tmp_path):
    """同系列近似型号不得当成同一颗：PART-A 与 PART-A1 是两个料号。"""
    root = make_library(tmp_path, [entry("PART-A")], originals={"doc.txt": b"doc"})
    store = ss.SpecStore(root)
    assert store.query({"manufacturerPart": "PART-A1"})["status"] == ss.STATUS_MISS
    assert store.query({"manufacturerPart": "PART-A"})["status"] == ss.STATUS_HIT


def test_part_number_decoding_is_not_accepted(tmp_path):
    """料号字符串里带 6R3 不代表 6.3 V；库内没条目就必须未命中。"""
    root = make_library(tmp_path, [entry("PART-A")], originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "CAP-10U-6R3"})
    assert got["status"] == ss.STATUS_MISS
    assert got["valueV"] is None


def test_identity_incomplete_without_part_number(tmp_path):
    root = make_library(tmp_path, [entry("PART-A")], originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"designator": "C1", "value": "10uF"})
    assert got["status"] == ss.STATUS_IDENTITY_INCOMPLETE
    assert got["valueV"] is None


def test_source_missing_is_reported_as_missing_not_as_hit(tmp_path):
    root = make_library(tmp_path, [entry("PART-A")])
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_SOURCE_MISSING
    assert got["evidenceLevel"] == ss.LEVEL_MISSING


def test_source_tampered_hash_mismatch_is_rejected(tmp_path):
    root = make_library(tmp_path, [entry("PART-A")], originals={"doc.txt": b"doc"})
    # 原件被改：声明哈希仍是旧的
    (root / "originals" / "doc.txt").write_bytes(b"tampered")
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_SOURCE_TAMPERED
    assert got["valueV"] is None


def test_arbitrary_hash_cannot_pass(tmp_path):
    """任意哈希（不对应任何真实原件）不能冒充厂家证据。"""
    root = make_library(tmp_path, [entry("PART-A", source={
        "path": "originals/none.txt", "sha256": "a" * 64})],
        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_SOURCE_MISSING


def test_non_hex_hash_is_entry_invalid(tmp_path):
    root = make_library(tmp_path, [entry("PART-A", source={
        "path": "originals/doc.txt", "sha256": "not-a-hash"})],
        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_ENTRY_INVALID


def test_entry_missing_required_fields_is_invalid(tmp_path):
    bad = entry("PART-A")
    bad["parameters"] = {"ratedVoltage": {"name": "Rated Voltage", "value": 10.0,
                                          "unit": "V"}}  # 缺 conditions
    root = make_library(tmp_path, [bad], originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_ENTRY_INVALID
    assert any("conditions" in p for p in got["matches"][0]["problems"])


def test_manufacturer_mismatch_is_conflict(tmp_path):
    """同一料号但厂家不同 → 冲突，不合并、不择优。"""
    root = make_library(tmp_path, [entry("PART-A", maker="MAKER-A")],
                        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A",
                                    "manufacturer": "MAKER-Z"})
    assert got["status"] == ss.STATUS_CONFLICT
    assert got["conflicts"][0]["kind"] == "manufacturer-mismatch"


def test_conflicting_values_for_same_part_is_conflict(tmp_path):
    """同料号两条原件给出不同额定值 → 冲突，不静默取其一。"""
    root = make_library(tmp_path,
                        [entry("PART-A", value=10.0, entryId="E1"),
                         entry("PART-A", value=16.0, entryId="E2")],
                        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_CONFLICT
    assert sorted(got["valuesV"]) == [10.0, 16.0]


def test_version_differences_are_listed(tmp_path):
    """原件有版本差异必须列明。"""
    e1 = entry("PART-A", value=10.0, entryId="E1")
    e1["source"] = {"documentId": "DOC-1", "revision": "rev-1"}
    e2 = entry("PART-A", value=10.0, entryId="E2")
    e2["source"] = {"documentId": "DOC-1", "revision": "rev-2"}
    root = make_library(tmp_path, [e1, e2], originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_HIT
    assert len(got["versions"]) == 2
    assert any(c["kind"] == "source-version-differs" for c in got["conflicts"])


# ---------------------------------------------------------------- 单位

@pytest.mark.parametrize("value,unit,expected", [
    (6.3, "V", 6.3), (7.5, "V", 7.5), (10.0, "V", 10.0),
    (750.0, "mV", 0.75), (0.0063, "kV", 6.3),
])
def test_unit_conversion_is_self_consistent(tmp_path, value, unit, expected):
    root = make_library(tmp_path, [entry("PART-A", value=value, unit=unit)],
                        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_HIT
    assert got["valueV"] == pytest.approx(expected)


def test_unknown_unit_is_invalid_not_guessed(tmp_path):
    root = make_library(tmp_path, [entry("PART-A", value=6.3, unit="Vdc-ish")],
                        originals={"doc.txt": b"doc"})
    got = ss.SpecStore(root).query({"manufacturerPart": "PART-A"})
    assert got["status"] == ss.STATUS_ENTRY_INVALID


# ---------------------------------------------------------------- 模拟分离

def test_simulated_library_is_not_trusted_by_default():
    store = ss.SpecStore(SIM_LIB, kind="simulated")
    got = store.query({"manufacturerPart": "SIM-CAP-10U-7V5"})
    assert got["status"] != ss.STATUS_HIT
    assert got["valueV"] is None
    assert got["evidenceLevel"] == ss.LEVEL_SIMULATED


def test_simulated_library_stays_simulated_even_when_allowed():
    """显式允许后可用于测试，但 evidenceLevel 永远是 simulated，不会升级。"""
    store = ss.SpecStore(SIM_LIB, kind="simulated", allow_simulated=True)
    got = store.query({"manufacturerPart": "SIM-CAP-10U-7V5"})
    assert got["status"] == ss.STATUS_HIT
    assert got["valueV"] == 7.5
    assert got["evidenceLevel"] == ss.LEVEL_SIMULATED
    assert got["evidenceLevel"] != ss.LEVEL_VERIFIABLE


def test_simulated_and_real_are_physically_separate():
    """两个库必须分目录，且模拟条目不得出现在真实库。"""
    assert REAL_LIB.resolve() != SIM_LIB.resolve()
    real = json.loads((REAL_LIB / "entries.json").read_text(encoding="utf-8"))
    sim = json.loads((SIM_LIB / "entries.json").read_text(encoding="utf-8"))
    assert all(e.get("simulated") is not True for e in real["entries"])
    assert all(e.get("simulated") is True for e in sim["entries"])


# ---------------------------------------------------------------- 5 V 轨对照

@pytest.mark.parametrize("rated,expected_satisfied,relation", [
    (6.3, False, "below"),
    (7.5, True, "equal"),
    (10.0, True, "above"),
])
def test_five_volt_rail_threshold_cases(rated, expected_satisfied, relation):
    """5 V 轨 + 项目降额 1.5 → 阈值 7.5 V；等于阈值算满足。"""
    got = f09.compare_with_project_threshold(rated, 5.0, 1.5)
    assert got["thresholdV"] == pytest.approx(7.5)
    assert got["satisfied"] is expected_satisfied
    assert got["relation"] == relation
    assert "项目筛查阈值" in got["scope"]
    assert "厂家极限" in got["scope"]


def test_null_rating_is_not_comparable():
    got = f09.compare_with_project_threshold(None, 5.0, 1.5)
    assert got["comparable"] is False and got["satisfied"] is None


def test_unknown_rail_voltage_is_not_comparable():
    got = f09.compare_with_project_threshold(10.0, None, 1.5)
    assert got["comparable"] is False and got["satisfied"] is None


# ---------------------------------------------------------------- 五层分层

@pytest.mark.skipif(not (REAL_LIB/"originals/samsung_CL10A106KP8NNN_product_page.txt").is_file(), reason="local manufacturer excerpt required")
def test_spec_layers_separate_project_verifiable_missing():
    comp = {"designator": "C1", "name": "CL10A106KP8NNNC", "value": "10uF",
            "footprint": "C0603",
            "otherProperty": {"Manufacturer": "Samsung Electro-Mechanics",
                              "Manufacturer Part": "CL10A106KP8NNNC",
                              "Voltage Rating": "6.3V"}}
    layers = ss.spec_layers(comp, ss.SpecStore(REAL_LIB, kind="real"))
    # 工程自报的 6.3V 单独放在 project 层，绝不进入 verifiable 层
    assert layers["project"]["voltageRating"] == "6.3V"
    assert layers["verifiable"]["valueV"] == 10.0
    assert layers["missing"] == []
    assert layers["verifiable"]["sourceSha256"]


def test_project_self_report_never_becomes_manufacturer_evidence():
    """只有自填 Voltage Rating、没有完整料号 → 缺证，不采信自填值。"""
    comp = {"designator": "C1", "value": "10uF", "footprint": "C0603",
            "otherProperty": {"Voltage Rating": "6.3V"}}
    layers = ss.spec_layers(comp, ss.SpecStore(REAL_LIB, kind="real"))
    assert layers["verifiable"] is None
    assert layers["missing"]
    assert layers["query"]["status"] == ss.STATUS_IDENTITY_INCOMPLETE


@pytest.mark.skipif(not (REAL_LIB/"originals/samsung_CL10A106KP8NNN_product_page.txt").is_file(), reason="local manufacturer excerpt required")
def test_allowlist_never_exposes_project_fields():
    comp = {"designator": "C1", "value": "10uF", "footprint": "C0603",
            "otherProperty": {"Manufacturer": "Samsung Electro-Mechanics",
                              "Manufacturer Part": "CL10A106KP8NNNC",
                              "Voltage Rating": "6.3V"}}
    layers = ss.spec_layers(comp, ss.SpecStore(REAL_LIB, kind="real"))
    allowed = f09.spec_field_allowlist(layers)
    assert allowed["available"] is True
    blob = json.dumps(allowed, ensure_ascii=False)
    assert "6.3V" not in blob
    assert allowed["fields"]["value"] == 10.0


def test_allowlist_unavailable_when_no_verifiable_spec():
    comp = {"designator": "C1", "value": "10uF", "footprint": "C0603"}
    layers = ss.spec_layers(comp, ss.SpecStore(REAL_LIB, kind="real"))
    allowed = f09.spec_field_allowlist(layers)
    assert allowed["available"] is False


@pytest.mark.skipif(not (REAL_LIB/"originals/samsung_CL10A106KP8NNN_product_page.txt").is_file(), reason="local manufacturer excerpt required")
def test_query_tool_is_directly_callable():
    """任务书 09 §3.A.1 要求「实际可调用的本地规格查询工具」。"""
    got = ss.query_tool(REAL_LIB, {"manufacturerPart": "CL10A106KP8NNNC",
                                   "manufacturer": "Samsung Electro-Mechanics"})
    assert got["status"] == ss.STATUS_HIT
    assert got["valueV"] == 10.0
