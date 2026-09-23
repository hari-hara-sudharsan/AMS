"""LLM-as-judge rubrics for in-app eval trigger."""
from __future__ import annotations

SYSTEM_PROMPT = """You are a quality evaluator for LLM optimization changes.
Assess the proposed change strictly according to the specific question posed
in the evaluation prompt below. Respond ONLY with a valid JSON object with two
fields: "score" (float 0.0-1.0, where 1.0 = the change fully meets the stated
quality criterion) and "reasoning" (one sentence explaining your score). Do not
include any text outside the JSON object."""

RUBRICS: dict[str, str] = {
    # Trace-based eval: the original messages were replayed against the same
    # model with the compressed system prompt swapped in; compare real outputs.
    "prompt_compress": (
        "An LLM system prompt was compressed to reduce cost. The same request was "
        "run twice against the same model: once with the original system prompt and "
        "once with the compressed one.\n\n"
        "Request input:\n{sample_input}\n\n"
        "Output with ORIGINAL system prompt:\n{original_output}\n\n"
        "Output with COMPRESSED system prompt:\n{new_output}\n\n"
        "Do the following:\n"
        "1. Judge how well the ORIGINAL output answers the request (correctness, "
        "required fields/structure present, decisions and key facts right).\n"
        "2. Judge how well the COMPRESSED-prompt output answers the SAME request on "
        "the same dimensions.\n"
        "3. Score the compressed output RELATIVE to the original: 1.0 means it "
        "answers the request as well as or better than the original; 0.7-0.9 means "
        "slightly worse but still task-sufficient; below 0.7 means a clear drop in "
        "how well the request is answered.\n\n"
        "Judge ONLY task-sufficiency \u2014 do NOT penalize a shorter, less verbose, or "
        "less detailed answer as long as it still satisfies the request (required "
        "output schema/fields, correct decision, and key facts preserved). Only lower "
        "the score for genuine failures: wrong or missing required fields, incorrect "
        "decisions, factual errors, or drifting to a different task.\n\n"
        "Fabrication check: flag and score below 0.7 if the COMPRESSED-prompt output "
        "introduces any specific number, percentage, name, date, or claim that is not "
        "present in the request input or the ORIGINAL output \u2014 a confident-sounding "
        "but unsupported detail is a failure, not a stylistic difference."
    ),
    # Preview-based eval (no production traces): judge the prompt text directly.
    "prompt_compress_abstract": (
        "Original system prompt:\n{original_output}\n\n"
        "Compressed system prompt:\n{compressed_prompt}\n\n"
        "Evaluate whether an LLM receiving the compressed prompt could still perform "
        "the task to the same standard: are the essential instructions, constraints, "
        "required output structure, and decision rules preserved? Judge "
        "task-sufficiency, not verbatim wording \u2014 do NOT penalize the compressed "
        "prompt merely for being shorter or dropping restated/redundant text. Only "
        "lower the score when something operationally necessary to complete the task "
        "correctly is missing."
    ),
    "model_downgrade": (
        "A cheaper 'candidate' model is being evaluated as a replacement for a "
        "more expensive model on this task.\n\n"
        "Request input:\n{sample_input}\n\n"
        "Output from the CURRENT (more expensive) model:\n{original_output}\n\n"
        "Output from the CANDIDATE model ({candidate_model}):\n{candidate_output}\n\n"
        "Do the following:\n"
        "1. Judge how well the CURRENT model's output answers the request "
        "(correctness, accuracy, completeness, usefulness).\n"
        "2. Judge how well the CANDIDATE model's output answers the request on the "
        "same dimensions.\n"
        "3. Score the candidate RELATIVE to the current output: 1.0 means the "
        "candidate answers the request as well as or better than the current model; "
        "0.7-0.9 means slightly worse but still an acceptable answer; below 0.7 "
        "means a clear drop in how well the request is answered.\n\n"
        "Judge ONLY how well each output answers the request — do NOT penalize "
        "differences in wording, length, style, or formatting. Only lower the score "
        "when the candidate is genuinely worse at answering (factual errors, missing "
        "required information, or failure to follow the request).\n\n"
        "Fabrication check: flag and score below 0.7 if the CANDIDATE output "
        "introduces any specific number, percentage, name, date, or claim that is not "
        "present in the request input or the CURRENT model's output — a "
        "confident-sounding but unsupported detail is a failure, not a stylistic "
        "difference."
    ),
    "default": (
        "Feature: {feature}\n\n"
        "Optimization: {kind}\n\n"
        "Sample input:\n{sample_input}\n\n"
        "Original output:\n{original_output}\n\n"
        "Evaluate: does this optimization preserve the quality of the "
        "original LLM output for the given input?"
    ),
}


def get_rubric(kind: str) -> str:
    return RUBRICS.get(kind, RUBRICS["default"])