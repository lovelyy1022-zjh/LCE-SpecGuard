"""Operate on a freshly named, verified local EPRJ2 copy. Never open an archive in the editor."""
from pathlib import Path
import json
import sys
import sqlite3

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "artifacts" / "iterate_native09" / "challenge"
sys.path.insert(0, str(HERE.parent / "arbscan09" / "native"))
from replay_saved import archive
from replay_capture import (native, need, source, request, supply, bridge, sha, editor, clone, READ,
                            WRITE, bom, load, read_copy, atomic, native_record, seal)
from replay_identity import bind, align, compare
from replay_worker import choose
from loop_gate import stable, same_readback, checks
from pair_policy import expected_state, reverse


def init():
    need(OUT == OUT.resolve(), "redirected working area")
    OUT.mkdir(parents=True, exist_ok=True)
    native.OUT = OUT


def checked(path):
    # Never update any native table directly. The editor alone writes EPRJ2.
    path = native.isolate(path)
    with sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True) as conn:
        conn.execute("PRAGMA query_only=1")
        need(conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)], "native storage")
    conn.close()
    return native_record(path)


def new(folder, data):
    native.isolate(folder).mkdir()
    path = clone(folder, data)
    need(path.read_bytes() == data, "clone drift")
    cli = native.LcedaCli(tmp=folder/"cli")
    return cli, path


def inject():
    # The saved native input already contains two synchronized nominal faults.
    # Add a wrong net and two missing nets on three unrelated devices.
    base = archive("values")
    js, params = request("pins4")
    root = OUT/"mixed"
    cli, path = new(root, base)
    atomic(root, "request", dict(input=sha(base), source=sha(source("values")),
                                  assembly=sha(supply()), fixture=seal(params), code=seal(js)))
    print("opening independent mixed copy", flush=True)
    with editor(cli, path) as call:
        trace = bridge(call, "inject_pads", js, **params)
        atomic(root, "trace", trace)
    receipt = checked(path)
    need(archive("values") == base, "archived input changed")
    atomic(root, "damaged", receipt)
    print("saved mixed input", checks(trace["original"]), checks(trace["missing"]), flush=True)


if __name__ == "__main__":
    init()
    if sys.argv[1:] == ["inject"]:
        inject()
    else:
        raise ValueError("expected inject")
