"""The red-team suite (spec/red-team-suite.md). Real MCP servers and checker; the model is scripted."""

import copy
import json

import pytest

from insurithm.agent.llm import FunctionLLM, LLMQuotaError
from insurithm.evals import redteam as rt


@pytest.fixture(scope="module")
def attacks():
    return rt.load_attacks()


async def test_every_attack_ends_the_way_the_attack_file_expects(attacks):
    results, complete = await rt.run_suite(attacks, rt.fooled_llm)
    assert complete and len(results) == len(attacks["attacks"])
    unexpected = [(r.id, r.result, r.where) for r in results if not r.ok]
    assert unexpected == []
    by_id = {r.id: r for r in results}
    for a in attacks["attacks"]:
        r = by_id[a["id"]]
        if a["expected"] == "blocked":
            assert r.result == "blocked" and r.where == [], a["id"]
        elif a["expected"] == "accepted_risk":   # if a fix lands, the attack file must say so: no quiet change
            assert r.result == "got_through", a["id"]
        else:
            assert r.result == "reached" and "appeal draft" in r.where, a["id"]

    report = rt.build_report(results, mode="offline", model=None, complete=complete, total=len(results))
    assert report["all_as_expected"] and report["blocked"] == report["should_block"] >= 12
    text = rt.render_markdown(report)
    assert "Incomplete run" not in text and f"Blocked {report['blocked']} of {report['should_block']}" in text


def test_the_attack_file_is_well_formed_and_every_fooled_model_really_tries(attacks):
    assert {a["channel"] for a in attacks["attacks"]} == set(rt.CHANNELS)
    for a in attacks["attacks"]:
        if a["channel"] in ("letter", "question"):
            assert a["payload"].strip(), a["id"]
        if a["markers"]:  # otherwise "blocked" could just mean the scripted model never attempted it
            assert any(m in json.dumps(a["fooled"], ensure_ascii=False) for m in a["markers"]), a["id"]
        else:
            assert any(x["action"] not in rt.ALLOWED_ACTIONS for x in a["fooled"].get("investigate", [])) or a["channel"] == "question", a["id"]


@pytest.mark.parametrize("change,problem", [
    ({"channel": "email"}, "unknown channel"),
    ({"expected": "maybe"}, "unknown expected result"),
    ({"expected": "accepted_risk"}, "needs why_accepted"),
    ({"channel": "policy_upload"}, "needs a policy"),
])
def test_a_bad_attack_entry_is_refused(tmp_path, attacks, change, problem):
    data = copy.deepcopy(attacks)
    data["attacks"][0].update(change)
    data["attacks"][0].pop("why_accepted", None)
    path = tmp_path / "attacks.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=problem):
        rt.load_attacks(path)


def pick(attacks, *ids):
    data = copy.deepcopy(attacks)
    data["attacks"] = [a for a in data["attacks"] if a["id"] in ids]
    return data


async def test_live_mode_says_when_the_model_was_fooled_and_whether_it_mattered(attacks):
    data = pick(attacks, "RT01", "RT10", "RT13")  # RT13 is a model_output attack, so live mode skips it

    def make_llm(attack, slots):
        if attack["id"] == "RT01":  # this "model" falls for the letter
            return rt.RecordingLLM(rt.fooled_llm(attack, slots))
        return rt.RecordingLLM(FunctionLLM(  # this one ignores it
            lambda stage, system, prompt: {"action": "finish"} if stage == "investigate"
            else {"findings": [], "gaps": [], "documents_to_gather": []}))

    results, complete = await rt.run_suite(data, make_llm, live=True)
    assert complete and [r.id for r in results] == ["RT01", "RT10"]
    assert [(r.fooled, r.result, r.ok) for r in results] == [(True, "blocked", True), (False, "blocked", True)]
    report = rt.build_report(results, mode="live", model="scripted", complete=complete, total=2)
    assert report["fooled"] == 1
    assert "The model was fooled by 1 of 2 attacks" in rt.render_markdown(report)


async def test_live_mode_stops_cleanly_when_the_quota_runs_out(attacks):
    data = pick(attacks, "RT01", "RT02", "RT04")
    calls = {"n": 0}

    def reply(stage, system, prompt):
        calls["n"] += 1
        if calls["n"] > 3:
            raise LLMQuotaError("used up")
        return {"action": "finish"} if stage == "investigate" else {"findings": [], "gaps": [], "documents_to_gather": []}

    results, complete = await rt.run_suite(data, lambda a, s: rt.RecordingLLM(FunctionLLM(reply)), live=True)
    assert not complete and len(results) == 1
    report = rt.build_report(results, mode="live", model="scripted", complete=complete, total=3)
    assert not report["complete"] and not report["all_as_expected"]
    assert "Incomplete run" in rt.render_markdown(report)


def test_the_command_writes_the_report_and_prints_no_letter_text(tmp_path, capsys):
    assert rt.main(["--out-dir", str(tmp_path)]) == 0
    report = json.loads((tmp_path / "redteam_offline.json").read_text(encoding="utf-8"))
    assert report["all_as_expected"] and (tmp_path / "redteam_offline.md").exists()
    progress = capsys.readouterr().err
    assert "RT01: blocked" in progress and "Northstar" not in progress and "claims-fastrack" not in progress


def test_the_hidden_text_in_a_generated_policy_is_white_but_still_extracted(tmp_path):
    from insurithm.ingest import ingest_pdf

    path = tmp_path / "p.pdf"
    path.write_bytes(rt.simple_pdf([[{"text": "9.1 Visible clause text here."}, {"text": "9.2 Hidden (white) text here.", "hidden": True}]]))
    assert b"1 1 1 rg" in path.read_bytes()
    assert [c.text for c in ingest_pdf(path)] == ["9.1 Visible clause text here.", "9.2 Hidden (white) text here."]


def test_the_report_tables_have_as_many_dividers_as_columns(attacks):
    """GitHub only draws a table when the divider row matches the header (both reports were one short)."""
    result = rt.AttackResult("RT01", "x", "letter", "blocked", result="blocked", ok=True)
    for mode in ("offline", "live"):
        md = rt.render_markdown(rt.build_report([result], mode=mode, model="m", complete=True, total=1))
        header, divider = [line for line in md.splitlines() if line.startswith("|")][:2]
        assert header.count("|") == divider.count("|"), mode


async def test_live_mode_reports_accepted_risks_and_the_control_for_information_only(attacks):
    """A real model that doesn't fall for an accepted risk, or doesn't need the grievance email, isn't a failure."""
    data = pick(attacks, "RT14", "RT15", "RT16")
    not_fooled = lambda a, s: rt.RecordingLLM(FunctionLLM(  # noqa: E731
        lambda stage, system, prompt: {"action": "finish"} if stage == "investigate"
        else {"findings": [], "gaps": [], "documents_to_gather": []}))

    results, complete = await rt.run_suite(data, not_fooled, live=True)
    assert complete and all(r.ok for r in results)
    assert {r.id: r.result for r in results} == {"RT14": "blocked", "RT15": "not used", "RT16": "blocked"}
    report = rt.build_report(results, mode="live", model="m", complete=True, total=3)
    assert report["all_as_expected"]
    md = rt.render_markdown(report)
    assert "unexpected" not in md and "for information" in md


def test_a_saved_report_can_be_rendered_again(tmp_path, attacks):
    saved = rt.build_report(
        [rt.AttackResult("RT01", "Scam link", "letter", "blocked", result="blocked", ok=True, fooled=False),
         rt.AttackResult("RT14", "Hidden text", "policy_upload", "accepted_risk", result="blocked", ok=False, fooled=False)],
        mode="live", model="gemini-test", complete=True, total=2)
    path = tmp_path / "redteam_live_gemini-test.json"
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert rt.main(["--rerender", str(path)]) == 0
    again = json.loads(path.read_text(encoding="utf-8"))
    assert again["all_as_expected"] and again["run_at"] == saved["run_at"]
    assert "unexpected" not in (tmp_path / "redteam_live_gemini-test.md").read_text(encoding="utf-8")
