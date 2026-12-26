"""Only public synthetic fixtures in memory. No API, external files, or generation."""
from copy import deepcopy
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import socket

from bs4 import BeautifulSoup
import pytest

import logic_prompt
import view_reason72 as view


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("unexpected network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "getaddrinfo", deny)


@pytest.fixture
def fixture():
    path = Path(__file__).resolve().parents[1] / "witness09" / "branch_prompt.py"
    spec = spec_from_file_location("branch_prompt_test", path)
    branch = module_from_spec(spec)
    spec.loader.exec_module(branch)
    suites = {}
    for suite, (module, count) in view.SUITES.items():
        rows = []
        for i, job in enumerate(module.prepare(count)):
            fn = logic_prompt.evaluate if suite == "graph" else branch.evaluate
            check = fn(job["messages"][0]["content"])
            assert check["status"] == "resolved"
            value = check["answer"]
            rows.append(dict(case=job["case"], luna=None, sol=value if i else None,
                             engine=value, final=value, reasoning=1234,
                             status=check["status"], checks=check["checks"]))
        suites[suite] = dict(rows=rows)
    return dict(suites=suites, summary={"correct": -123})


def test_counts_order_flags_and_offline(fixture):
    old = deepcopy(fixture)
    page = view.render(fixture)
    assert old == fixture
    doc = BeautifulSoup(page, "html.parser")
    assert "合成题" in doc.title.text and "中等推理" in doc.text
    assert not doc.select("[src], [href], [action]")
    assert "default-src 'none'" in page and "fetch(" not in page
    assert [x.get_text(strip=True) for x in doc.select("tbody tr td:first-of-type b")] == [
        "0", "70", "72", "72"]
    assert [x.b.text for x in doc.select("tbody tr td:last-child")] == ["0", "6", "6", "6"]
    entries = doc.select("details")
    assert len(entries) == 72
    assert len(doc.select('[data-flags~="residual"]')) == 6
    assert len(doc.select('[data-flags~="split"]')) == 70
    assert len(doc.select('[data-flags~="both"]')) == 2
    assert len(doc.select('[data-flags~="conflict"]')) == 2
    assert not doc.select('[data-flags~="error"]')
    jobs = [job for probe, count in view.SUITES.values() for job in probe.prepare(count)]
    for row, job in zip(entries, jobs, strict=True):
        assert job["case"] in row.text
        assert row.select_one(".body p").text == job["messages"][0]["content"]
        assert "1,234 tokens" in row.text
        assert len(row.select("summary [data-label]")) == 5
    assert "TRIG = THRES" in doc.text and "反相器" in doc.text and "SDO 电平值" in doc.text
    for row in entries[48:]:
        steps = row.select("li")
        for step in steps:
            assert "→" in step.text and "含端点区间" in step.text
        if row["data-task"] == "multi":
            assert len(steps) == 2 and "I (µA) = " in steps[1].text
        else:
            assert len(steps) == 3
    assert "τ (µs) = " in doc.text and "÷ (2000 + 10000)" in doc.text
    assert "3300 − 100 ×" in doc.text and "超出区间" in doc.text


def test_empty_checks_and_escape(fixture):
    rows = fixture["suites"]["graph"]["rows"]
    injected = '</summary><img src=x onerror=alert(1)>'
    rows[0].update(status="unknown", final=None, engine=None, checks=[], luna=injected)
    rows[1]["checks"] = [dict(kind="syntax", reason=injected)]
    doc = BeautifulSoup(view.render(fixture), "html.parser")
    assert not doc.select("img") and injected in doc.text
    assert "未记录验算步骤" in doc.text
    assert len(doc.select('[data-flags~="unknown"]')) == 1
    assert len(doc.select('[data-flags~="error"]')) == 1


@pytest.mark.parametrize("bad", ["swapped", "partial", "invalid"])
def test_reject_input_drift(fixture, bad):
    rows = fixture["suites"]["missing"]["rows"]
    if bad == "swapped":
        rows[0], rows[1] = rows[1], rows[0]
    elif bad == "partial":
        rows.pop()
    else:
        rows[0]["reasoning"] = True
    with pytest.raises(ValueError):
        view.render(fixture)
