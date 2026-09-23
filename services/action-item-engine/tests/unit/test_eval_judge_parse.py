"""Unit tests for the enriched judge-response parsing + artifact preview helpers.

These back the "View evaluation details" transparency feature: the eval now
persists the judge's reasoning and a preview of the before/after artifacts per
testcase, so the dashboard can show why each trace scored what it did.
"""
from __future__ import annotations

from domains.eval_gate.runner import _parse_judge_response, _parse_judge_score, _preview, _TRACE_TEXT_CAP


def test_parse_clean_json_returns_score_and_reasoning():
    score, reasoning = _parse_judge_response('{"score": 0.85, "reasoning": "Outputs match closely."}')
    assert score == 0.85
    assert reasoning == "Outputs match closely."


def test_parse_fenced_json_block():
    content = '```json\n{"score": 0.9, "reasoning": "Equivalent answer."}\n```'
    score, reasoning = _parse_judge_response(content)
    assert score == 0.9
    assert reasoning == "Equivalent answer."


def test_parse_score_clamped_to_unit_range():
    assert _parse_judge_response('{"score": 1.4}')[0] == 1.0
    assert _parse_judge_response('{"score": -0.2}')[0] == 0.0


def test_parse_score_only_yields_empty_reasoning():
    score, reasoning = _parse_judge_response('{"score": 0.75}')
    assert score == 0.75
    assert reasoning == ""


def test_parse_garbled_partial_json_regex_fallback():
    # Token limit truncated the JSON — no closing brace; regex must still recover both.
    content = 'Here is my verdict: score: 0.6, reasoning: "candidate dropped a required field'
    score, reasoning = _parse_judge_response(content)
    assert score == 0.6
    assert reasoning == "candidate dropped a required field"


def test_parse_empty_content():
    assert _parse_judge_response("") == (None, "")
    assert _parse_judge_response("no json at all here") == (None, "")


def test_parse_judge_score_still_returns_float_only():
    # Backwards-compatible shim used elsewhere in the codebase.
    assert _parse_judge_score('{"score": 0.42, "reasoning": "x"}') == 0.42
    assert _parse_judge_score("") is None


def test_preview_trims_and_caps():
    assert _preview(None) == ""
    assert _preview("  hello  ") == "hello"
    long = "x" * (_TRACE_TEXT_CAP + 500)
    assert len(_preview(long)) == _TRACE_TEXT_CAP
    assert len(_preview(long, 10)) == 10


def test_preview_stringifies_non_strings():
    assert _preview(123) == "123"
    assert _preview(["a", "b"]) == "['a', 'b']"
