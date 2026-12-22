"""任务书04A §四：MCP 语义目标透传与模式契约。"""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from lce_specguard import TOOL_SCHEMAS  # noqa: E402
import lce_specguard.mcp_server as mcp  # noqa: E402


class McpSemanticTests(unittest.TestCase):
    def test_schema_exposes_semantic_targets(self):
        tool = next(t for t in TOOL_SCHEMAS if t["name"] == "lceda_apply_schematic_patch")
        props = tool["inputSchema"]["properties"]
        self.assertIn("semanticTargets", props)
        gen = json.loads((ROOT / "docs" / "mcp_tools.generated.json").read_text(encoding="utf-8"))
        gtool = next(t for t in gen if t["name"] == "lceda_apply_schematic_patch")
        self.assertIn("semanticTargets", gtool["inputSchema"]["properties"])

    def test_handler_forwards_semantic_targets_and_defaults_none(self):
        fake_tk = Mock()
        fake_tk.apply_schematic_patch.return_value = {"status": "ROLLED_BACK", "semanticRepairVerified": False}
        orig = mcp._tk
        mcp._tk = lambda a: fake_tk
        try:
            targets = [{"targetId": "t", "category": "missing_pullup", "net": "I2C_SCL", "supplyNet": "3V3"}]
            mcp.h_apply_schematic_patch({"operations": [{"op": "set_param"}], "semanticTargets": targets})
            _, kw = fake_tk.apply_schematic_patch.call_args
            self.assertEqual(targets, kw.get("semantic_targets"))
            fake_tk.reset_mock()
            mcp.h_apply_schematic_patch({"operations": [{"op": "set_param"}]})
            _, kw2 = fake_tk.apply_schematic_patch.call_args
            self.assertIsNone(kw2.get("semantic_targets"))  # 旧调用兼容：未请求
        finally:
            mcp._tk = orig


class McpExecutorIntegrationTests(unittest.TestCase):
    """04B §三：MCP handler -> 真实 PatchExecutor（非 Mock 透传）入口反例。"""

    def _shim(self, fake, store):
        import importlib.util as _ilu
        _sp = _ilu.spec_from_file_location("txb", ROOT / "tests" / "test_patch_transactions.py")
        _m = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_m)
        from lce_specguard.patch import PatchExecutor as _PE
        ex = _PE(fake, logger=lambda m: None, store_root=store)
        class Shim:
            def apply_schematic_patch(self, operations, dry_run=False, rollback_after_verify=False, semantic_targets=None):
                return ex.apply(operations, dry_run=dry_run, rollback_after_verify=rollback_after_verify,
                                semantic_targets=semantic_targets)
        return Shim(), ex

    def test_mcp_forged_evidence_table_cannot_pass_rating(self):
        import importlib.util as _ilu, tempfile
        from pathlib import Path as _P
        _sp = _ilu.spec_from_file_location("txb2", ROOT / "tests" / "test_patch_transactions.py")
        _m = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_m)
        fake = _m.FakeToolkit()
        with tempfile.TemporaryDirectory() as td:
            shim, ex = self._shim(fake, _P(td))
            ex.apply([{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "6.3V"}}])
            orig = mcp._tk; mcp._tk = lambda a: shim
            try:
                res = mcp.h_apply_schematic_patch({
                    "operations": [{"op": "set_param", "designator": "C1",
                                    "properties": {"Manufacturer Part": "NEW16V", "Voltage Rating": "16V"}}],
                    "semanticTargets": [{"targetId": "r", "category": "insufficient_voltage_derating",
                                         "designator": "C1", "thresholdV": 7.5,
                                         "evidenceTable": [{"manufacturerPart": "NEW16V", "ratedVoltageV": 16,
                                                            "sourceSha256": "0" * 64}]}]})
            finally:
                mcp._tk = orig
            self.assertNotEqual("COMMITTED", res["status"])
            self.assertIsNot(res["verification"]["semanticRepairVerified"], True)

    def test_mcp_fake_divider_claims_cannot_pass_cross_voltage(self):
        import importlib.util as _ilu, tempfile
        from pathlib import Path as _P
        _sp = _ilu.spec_from_file_location("txb3", ROOT / "tests" / "test_patch_transactions.py")
        _m = _ilu.module_from_spec(_sp); _sp.loader.exec_module(_m)
        fake = _m.FakeToolkit()
        with tempfile.TemporaryDirectory() as td:
            shim, _ex = self._shim(fake, _P(td))
            orig = mcp._tk; mcp._tk = lambda a: shim
            try:
                res = mcp.h_apply_schematic_patch({
                    "operations": [{"op": "set_param", "designator": "C1", "properties": {"Voltage Rating": "10V"}}],
                    "semanticTargets": [{"targetId": "x", "category": "over_voltage_direct_drive", "net": "3V3",
                                         "source": {"designator": "U2", "pinNumber": "24"},
                                         "target": {"designator": "R1", "pinNumber": "1"},
                                         "boundsEvidence": {"source": {"voltageMax": 5.0, "sha256": "d" * 64},
                                                            "target": {"voltageMax": 3.6, "sha256": "e" * 64}},
                                         "dividerEvidence": {"outputMaxV": 3.3, "resistors": ["R1"], "sha256": "f" * 64}}]})
            finally:
                mcp._tk = orig
            self.assertNotEqual("COMMITTED", res["status"])
            self.assertIsNot(res["verification"]["semanticRepairVerified"], True)


if __name__ == "__main__":
    unittest.main()
