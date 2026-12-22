# -*- coding: utf-8 -*-
"""导出指定 Case 的电气上下文快照到仓库。"""
import json, sys
from pathlib import Path

WS = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(WS / "src"))
sys.path.insert(0, str(WS / "tests" / "cases"))
from lce_specguard import AgentToolkit, LcedaCli
import registry

CASE = sys.argv[1] if len(sys.argv) > 1 else "case1_clean_mcu"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else WS / "tests" / "cases" / CASE / "context_snapshot.json"

proj = registry.project_name(CASE)
print("case:", CASE, " project:", proj)

cli = LcedaCli()
sess = cli.open_project(proj)
print("session:", sess.session_id)
try:
    tk = AgentToolkit(sess, cli, logger=print)
    boot = tk.boot()
    print("选中:", json.dumps(boot.get("selected"), ensure_ascii=False))
    ctx = tk.extract_electrical_context()
    print("summary:", json.dumps(ctx["summary"], ensure_ascii=False))
    erc = tk.erc_errors()
    print("ERC: passed=%s error=%s warn=%s" % (erc["passed"], erc["errorCount"], erc["warningCount"]))

    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "case": CASE,
        "project": boot["project"],
        "projectName": proj,
        "identity": {"schematicName": tk.schematic_name, "pageName": tk.page_name},
        "summary": ctx["summary"],
        "components": ctx["components"],
        "nets": ctx["nets"],
        "erc": {"passed": erc["passed"], "errorCount": erc["errorCount"],
                "warningCount": erc["warningCount"], "errors": erc.get("errors"),
                "warnings": erc.get("warnings")},
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written:", OUT, OUT.stat().st_size, "bytes")

    registry.update(CASE, projectUuid=boot["project"]["uuid"],
                    schematic=tk.schematic_name)
    print("registry updated")
finally:
    cli.close(sess)
