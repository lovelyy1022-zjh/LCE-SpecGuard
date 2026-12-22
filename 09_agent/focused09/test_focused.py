import json
from pathlib import Path
import socket

import pytest

from focused import BASE, Catalog, FocusedReview, legacy
from review_focus import main, replay, report, screen, write
from run import read
from agent import save
from trace_first import audit

MIXED = (BASE.parent / "filter09/two_returns.json").read_bytes()
BENCH = BASE / "bench"
BAD = (BASE.parent / "frozen/case2_injected/input.json").read_bytes()
FIRST = dict(at1="U1.1", count1="1+", verdict1="BYPASS_PRESENT",
             at2="U2.1", count2="1+", verdict2="BYPASS_PRESENT")
FIXED = dict(at1="U2.1", count1="0", verdict1="missing_input_capacitor")


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    def deny(*args, **kwargs):
        pytest.fail("network access")
    monkeypatch.setattr(socket.socket, "connect", deny)
    monkeypatch.setattr(socket, "create_connection", deny)


class Stub:
    mode = "offline-double"

    def __init__(self, answers):
        self.answers = answers

    def respond(self, req, label):
        obj = self.answers.get(label)
        if isinstance(obj, Exception):
            raise obj
        if obj is None:
            props = req["format"]["properties"]
            if "item1" in props:
                obj = {k: v["enum"][4*i+2] for i, (k, v) in enumerate(props.items())}
            else:
                obj = {k: v.get("enum", ["decline"])[-1] for k, v in props.items()}
                if "action" in props:
                    obj = dict(action="report_only")
        return json.dumps(obj)


def run(raw=MIXED, **answers):
    result = FocusedReview(raw, Stub(answers)).review()
    assert not result["executed"] and not result["executable"] and not result["ready"]
    labels = [x["label"] for x in result["requests"]]
    assert len(labels) == len(set(labels))
    return result


def payload(result, label):
    req, = [r["request"] for r in result["requests"] if r["label"] == label]
    text = req["messages"][1]["content"]
    for token in ("matched", "state", "screen", "verdict", "answer", "issued", "conflictDetails",
                  "expected", "LOW_RATING", "BYPASS_PRESENT", ".json", "http", "history"):
        assert token not in text
    return json.loads(text)


@pytest.mark.parametrize("initial", [FIRST, dict(FIRST, at2="C4.2"), dict(FIRST, at2="J7.1")])
def test_recheck_only_disputed(initial):
    r = run(N1=initial, N1_reanswer=FIXED)
    t = r["tools"][0]
    assert t["recheck"]["retained"] == ["U1.1"]
    assert t["answerSource"] == {"U1.1": "first", "U2.1": "second"}
    assert t["finalChecks"] == ["consistent"] * 2
    data = payload(r, "N1_reanswer")
    assert [p["supply"] for p in data["loads"]] == ["U2.1"]
    assert {p["at"].split(".")[0] for p in data["pins"]} == {"U2", "C4"}
    assert [f["evidence"] for f in r["findings"]] == ["U2.1"]
    assert not r["proposals"] and not r["failures"]
    assert "|FEED|U2.1|复答|" in report(r)


@pytest.mark.parametrize("again", [dict(FIXED, at1="U2.1"), dict(FIXED, at1="C4.2"),
                                    dict(FIXED, count1="1+"), {}, TimeoutError("offline")])
def test_keep_verified_defect_when_other_object_fails(again):
    first = dict(FIRST, count1="0", verdict1="missing_input_capacitor",
                 count2="0", verdict2="missing_input_capacitor")
    r = run(N1=first, N1_reanswer=again)
    t = r["tools"][0]
    assert t["recheck"]["retained"] == ["U2.1"]
    assert [f["evidence"] for f in r["findings"]] == ["U2.1"]
    assert [p["at"] for p in r["pending"] if p["net"] == "FEED"] == ["U1.1"]
    assert not r["completeReview"]
    assert r["finalized"] == bool(again and not isinstance(again, Exception))


def test_duplicate_and_reorder():
    both = dict(FIRST, at2="U1.1")
    r = run(N1=both, N1_reanswer=both)
    assert r["tools"][0]["final"] == [] and not r["findings"]
    assert len([p for p in r["pending"] if p["net"] == "FEED"]) == 2
    valid = dict(FIXED, at2="U1.1", count2="1+", verdict2="BYPASS_PRESENT")
    t = run(N1=valid)["tools"][0]
    assert "recheck" not in t and t["finalChecks"] == ["consistent", "consistent"]


def test_unknown_return_preserved():
    first = dict(at1="U80.4", count1="?", verdict1="evidence_missing",
                 at2="U83.6", count2="1+", verdict2="BYPASS_PRESENT")
    r = run((BENCH/"h08.json").read_bytes(), N1=first)
    assert "recheck" not in r["tools"][0]
    assert r["tools"][0]["finalChecks"] == ["unresolved", "consistent"]
    assert any(p["at"] == "U80.4" for p in r["pending"])


RATING = dict(item1="C44.2@E1@RATING_SUFFICIENT", item2="C46.1@E2@RATING_UNKNOWN")


@pytest.mark.parametrize("second,status", [
    (dict(item1="C46.1@E2@LOW_RATING"), "LOW_RATING"),
    (dict(item1="C46.1@E2@RATING_SUFFICIENT"), "conflict"),
    (dict(item1="C46.1@E2@RATING_UNKNOWN"), "pending"),
    (dict(item1="C46.1@E1@LOW_RATING"), "pending"),
    (dict(item1="C44.2@E1@LOW_RATING"), "pending"),
    (TimeoutError("offline"), "pending"),
])
@pytest.mark.skipif(not (BASE/"private/samsung_low.html").exists() or not (BASE/"private/samsung.html").exists(), reason="local manufacturer pages required")
def test_rating_subset_preserves_citation(second, status):
    r = run((BENCH/"h06.json").read_bytes(), N3_rating=RATING, N3_rating_reanswer=second)
    rec = r["ratings"]["VIN"]
    assert rec["conflicts"] == ["C46.1"]
    assert rec["answerSource"]["C44.2"] == "first"
    assert rec["final"] == {"C44.2": "RATING_SUFFICIENT", "C46.1": status}
    part, = payload(r, "N3_rating_reanswer")["parts"]
    assert (part["at"], part["citation"], part["ratingV"], part["minimumV"]) == ("C46.1", "E2", 6.3, 7.5)
    assert part["supplyPins"] == ["U66.2"]
    assert [p["net"] for p in part["terminals"]] == ["VIN", "SEC5"]
    assert bool([f for f in r["findings"] if f["evidence"] == "C46.1"]) == (status == "LOW_RATING")


@pytest.mark.skipif(not (BASE/"private/samsung_low.html").exists() or not (BASE/"private/samsung.html").exists(), reason="local manufacturer pages required")
def test_changed_evidence_blocks_second_question():
    class Changing(Catalog):
        count = 0

        def lookup(self, comp):
            q = super().lookup(comp)
            if comp["designator"] == "C46":
                self.count += 1
                if self.count == 2:
                    return dict(q, manufacturerVerified=False, status="tampered", valueV=None)
            return q
    lib = Changing()
    r = FocusedReview((BENCH/"h06.json").read_bytes(), Stub({"N3_rating": RATING}), lib).review()
    assert lib.count == 2 and not r["finalized"]
    assert r["ratings"]["VIN"]["final"] == {"C44.2": "RATING_SUFFICIENT", "C46.1": "pending"}
    assert not any(x["label"] == "N3_rating_reanswer" for x in r["requests"])


@pytest.mark.parametrize("raw,net,status", [(BAD,"VBUS","family-only"),
    ((BENCH/"h07.json").read_bytes(),"VBUS","unbound-return")])
def test_no_challenge_for_genuine_unknown(raw, net, status):
    rec = run(raw)["ratings"][net]
    if status == "family-only" and not (BASE/"private/fh.pdf").exists():
        status = "unavailable"
    assert rec["items"][0]["source"]["status"] == status
    assert not rec["triggered"] and set(rec["final"].values()) == {"pending"}


def test_no_claim_on_missing_original():
    claim = dict(item1="C1.1@E1@RATING_SUFFICIENT")
    r = run(BAD, N8_rating=claim, N8_rating_reanswer=claim)
    assert r["ratings"]["VBUS"]["final"]["C1.1"] == "conflict"
    assert payload(r, "N8_rating_reanswer")["parts"][0]["ratingV"] is None
    assert not any(f["evidence"] == "C1.1" for f in r["findings"])


@pytest.mark.parametrize("board,ref,power,bus,count", [
    ("h09","U180","BYPASS_PRESENT","compliant:pullup_present","1"),
    ("h10","U185","missing_decoupling","missing_pullup","0"),
    ("h11","U190","BYPASS_PRESENT","missing_pullup","0"),
    ("h12","U195","missing_decoupling","compliant:pullup_present","1")])
def test_abstention_with_evidence(board, ref, power, bus, count):
    r = run((BENCH/(board+".json")).read_bytes(),
            N1=dict(at=ref+".1", verdict="NA"), N3=dict(at=ref+".6", verdict="NA", count="1"),
            N1_reanswer=dict(at=ref+".1", verdict=power),
            N3_reanswer=dict(at=ref+".6", verdict=bus, count=count))
    assert payload(r, "N1_reanswer")["rangeNF"] == [10.0, 1000.0]
    assert payload(r, "N3_reanswer")["rangeOhms"] == [1000.0, 10000.0]
    assert {f["category"] for f in r["findings"] if f["confirmed"]} == {
        v for v in (power, bus) if v.startswith("missing")}
    assert all(t["recheck"]["state"] == "consistent" for t in r["tools"] if t["net"] != "GND")
    assert not r["proposals"] and not r["failures"]


def test_action_still_requires_model_and_preflight():
    r = run((BENCH/"h10.json").read_bytes(),
            N3_reanswer=dict(at="U185.6", count="0", verdict="missing_pullup"),
            N3_action=dict(action="propose_repair"),
            N3_params=dict(at="U185.6", value="4700", to="supply"))
    assert len(r["validation"]) == 1 and not r["validation"][0]["rejectedWholePlan"]
    assert r["proposals"][0]["at"] == "U185.6" and not r["executed"]


@pytest.mark.parametrize("old,new,net", [(b"100nF", b"unspecified", "3V3"),
                                          (b"4.7k", b"unspecified", "SCL")])
def test_abstention_without_part_value(old, new, net):
    r = run((BENCH/"h09.json").read_bytes().replace(old, new))
    t, = [t for t in r["tools"] if t["net"] == net]
    assert "recheck" not in t and any(p["net"] == net for p in r["pending"])
    assert not r["proposals"] and not r["failures"]


def test_missing_return_blocks_decoupling():
    raw = (BENCH/"h10.json").read_bytes().replace(b"VSS", b"EN", 1)
    r = run(raw, N1=dict(at="U185.1", verdict="missing_decoupling"))
    assert any(p["reason"] == "ambiguous-return" for p in r["pending"])
    assert not any(f["confirmed"] for f in r["findings"])
    assert not r["proposals"]


def test_failed_recheck_no_action():
    r = run((BENCH/"h09.json").read_bytes(),
            N1_reanswer=dict(at="C170.2", verdict="missing_decoupling"),
            N3_reanswer=dict(at="U180.6", verdict="missing_pullup", count="0"))
    assert len(r["findings"]) == 2 and not any(f["confirmed"] for f in r["findings"])
    assert not r["proposals"] and not any(x["phase"] == "action" for x in r["requests"])


def test_projection_rejects_injected_symbol():
    r = run(MIXED.replace(b"LOCAL", b"answer"), N1=FIRST)
    assert not r["finalized"] and not any(q["label"] == "N1" for q in r["requests"])


def test_default_offline_and_no_overwrite(tmp_path):
    path = tmp_path / "out"
    args = ["--input", str(BASE.parent/"frozen/case2_injected/input.json"), "--out", str(path)]
    assert main(args) == 0
    assert read(path/"checks.json") == screen(BAD)
    before = (path/"report.md").read_bytes()
    assert "7.5 V" in before.decode() and ("family-only" if (BASE/"private/fh.pdf").exists() else "unavailable") in before.decode()
    with pytest.raises(FileExistsError):
        main(args + ["--local"])
    assert (path/"report.md").read_bytes() == before


@pytest.mark.skipif(not (BASE/"private/samsung_low.html").exists() or not (BASE/"private/samsung.html").exists(), reason="local manufacturer pages required")
def test_replay_and_tamper(tmp_path):
    stub = Stub({"N3_rating": RATING, "N3_rating_reanswer": dict(item1="C46.1@E2@LOW_RATING")})
    stub.mode = "local-single"
    raw = (BENCH/"h06.json").read_bytes()
    r = FocusedReview(raw, stub).review()
    write(tmp_path, r)
    save(tmp_path/"001_identity.json", dict(request=None, label="identity", status=200,
         raw=json.dumps(dict(models=[dict(name=legacy.EXPECTED_MODEL, digest=legacy.EXPECTED_DIGEST)]))))
    for i, row in enumerate(r["requests"], 2):
        path = tmp_path / f"{i:03d}_{row['label']}.json"
        save(path, dict(request=row["request"], label=row["label"], status=200,
             raw=json.dumps(dict(model=legacy.EXPECTED_MODEL, done=True, done_reason="stop",
                                 message=dict(content=row["raw"])))))
    assert replay(raw, tmp_path) == r
    from score_focus import grade_replay
    key = read(BASE/"sealed.json")["h06"]
    scored = grade_replay(raw, tmp_path, key)
    assert len(scored["rows"]) == 4
    assert [(row["answerSource"], row["supported"]) for row in scored["rows"]
            if row["expected"]["task"] == "rating"] == [("first", True), ("second", True)]
    with pytest.raises(ValueError):
        grade_replay(raw, tmp_path, dict(key, sha256="invalid"))
    with pytest.raises(ValueError):
        replay(raw + b" ", tmp_path)
    path.write_text(path.read_text(encoding="utf8").replace("minimumV", "fakeV"), encoding="utf8")
    with pytest.raises(ValueError):
        replay(raw, tmp_path)


@pytest.mark.skipif(not (BASE/"sealed_run.json").exists(), reason="sealed historical archive required")
def test_historical_first_only():
    data = audit()
    assert data == read(Path(__file__).with_name("triggers.json"))
    assert data["matchedFirst"] == 40 and data["followupsWithheld"] == 20
    assert data["cases"]["h08"]["retained"] == [dict(at="U83.6", count="1+", verdict="BYPASS_PRESENT")]

def test_public_missing_original_cannot_confirm(tmp_path):
    raw = (BENCH / "h06.json").read_bytes()
    r = FocusedReview(raw, Stub({"N3_rating": RATING, "N3_rating_reanswer":
        {"item1": "C44.2@E1@RATING_SUFFICIENT"}}), Catalog(tmp_path)).review()
    rec = r["ratings"]["VIN"]
    assert r["finalized"] and not r["executed"]
    assert all(x["source"]["status"] == "unavailable" for x in rec["items"])
    assert rec["conflicts"] == ["C44.2"]
    assert rec["final"] == {"C44.2": "conflict", "C46.1": "pending"}
    assert not any(f["category"] == "insufficient_voltage_derating" for f in r["findings"])


def test_public_replay_rejects_edited_answer(tmp_path):
    # Synthetic transport, no manufacturer data or live inference.
    client = Stub({"N1": FIRST, "N1_reanswer": FIXED})
    client.mode = "local-single"
    r = FocusedReview(MIXED, client).review()
    write(tmp_path, r)
    save(tmp_path/"001_identity.json", dict(request=None, label="identity", status=200,
         raw=json.dumps(dict(models=[dict(name=legacy.EXPECTED_MODEL, digest=legacy.EXPECTED_DIGEST)]))))
    for i, row in enumerate(r["requests"], 2):
        save(tmp_path/f"{i:03d}_{row['label']}.json", dict(request=row["request"], label=row["label"],
             status=200, raw=json.dumps(dict(model=legacy.EXPECTED_MODEL, done=True,
             done_reason="stop", message=dict(content=row["raw"])))))
    assert replay(MIXED, tmp_path) == r
    p = tmp_path/"003_N1_reanswer.json"
    record = read(p)
    body = json.loads(record["raw"])
    body["message"]["content"] = json.dumps(dict(FIXED, verdict1="BYPASS_PRESENT", count1="1+"))
    record["raw"] = json.dumps(body)
    p.write_text(json.dumps(record), encoding="utf8")
    with pytest.raises(ValueError):
        replay(MIXED, tmp_path)
