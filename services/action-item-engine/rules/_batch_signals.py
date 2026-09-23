"""Multi-signal batchability detection for the batch_candidate rule.

Three signal families combined into a weighted confidence score:

A. behavioral_signal — how the workload *behaves* in Langfuse traces:
   bursty/cron-like arrivals (high CV of inter-arrival gaps) and the absence
   of conversational sessions both point at pipeline work, not a human waiting.
B. prompt_signal — what the *system prompt* says: batch-pipeline phrasing
   ("process each record", "summarize the following", ...) vs interactive
   phrasing ("the user will ask", "ask clarifying questions", ...).
C. llm_classify — LLM-as-judge on the distinct system prompt. Last resort:
   env-flagged off by default, only consulted when the heuristic score is in
   the ambiguous band, cached per prompt hash, routed through our own gateway
   tagged ae.project:default / ae.agent_name:aep-batch-classifier so its real
   spend is visible in cost/optimization views instead of being invisible.

Plus the legacy keyword_signal on ae.usecase (kept as one weighted input,
no longer the sole gate).

Every signal is fail-open: on bad/missing data it returns None and is simply
excluded from the weighted combination (weights renormalize over the signals
that produced a value). The latency-SLA veto in batch_candidate remains
absolute and is NOT part of this scoring.
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import time
from datetime import datetime
from typing import Any, Optional

import httpx

logger = logging.getLogger(__name__)

# --- weights & thresholds (env-tunable) -------------------------------------

DEFAULT_WEIGHTS = {"keyword": 0.40, "behavioral": 0.25, "prompt": 0.35}
DEFAULT_CONFIDENCE_THRESHOLD = 0.5
# Heuristic scores within +/- this band around the threshold are "ambiguous"
# and eligible for the LLM judge tiebreak (when enabled).
AMBIGUOUS_BAND = 0.15

# --- A. behavioral -----------------------------------------------------------

_MIN_TIMESTAMPS = 5


def behavioral_signal(
    timestamps: list[datetime],
    session_flags: list[bool],
) -> tuple[Optional[float], dict]:
    """Score batch-likeness from trace arrival pattern + session usage.

    - burstiness: coefficient of variation (CV) of inter-arrival gaps.
      Cron/batch jobs arrive in tight clusters separated by long idle gaps
      (CV >= ~2); interactive human traffic is a steadier drip (CV ~ 1).
      Mapped linearly: CV<=0.5 -> 0.0, CV>=2.5 -> 1.0.
    - sessionless share: fraction of traces WITHOUT a session_id. Batch
      pipelines don't hold conversational sessions.

    score = 0.5*burstiness + 0.5*sessionless. None when <_MIN_TIMESTAMPS
    usable timestamps (not enough evidence either way).
    """
    try:
        ts = sorted(t for t in timestamps if isinstance(t, datetime))
        if len(ts) < _MIN_TIMESTAMPS:
            return None, {"reason": "insufficient_timestamps", "n": len(ts)}
        gaps = [(b - a).total_seconds() for a, b in zip(ts, ts[1:])]
        mean_gap = sum(gaps) / len(gaps)
        if mean_gap <= 0:
            # All traces at the same instant — maximally bursty.
            cv = 3.0
        else:
            var = sum((g - mean_gap) ** 2 for g in gaps) / len(gaps)
            cv = math.sqrt(var) / mean_gap
        burstiness = min(max((cv - 0.5) / 2.0, 0.0), 1.0)

        flags = [bool(f) for f in session_flags]
        sessionless = 1.0 - (sum(flags) / len(flags)) if flags else 0.5

        score = 0.5 * burstiness + 0.5 * sessionless
        return round(score, 4), {
            "interarrival_cv": round(cv, 3),
            "burstiness": round(burstiness, 3),
            "sessionless_share": round(sessionless, 3),
            "n_traces": len(ts),
        }
    except Exception as exc:  # fail-open: bad data contributes nothing
        logger.debug("behavioral_signal: error: %s", exc)
        return None, {"reason": "error"}


# --- B. system-prompt heuristics ---------------------------------------------

_BATCH_MARKERS = [
    r"\bprocess (each|every|the following|all)\b",
    r"\bsummari[sz]e the following\b",
    r"\bfor each (record|row|item|document|entry|file)\b",
    r"\bgenerate (a|the) (report|digest|summary)\b",
    r"\bextract\b.{0,40}\b(from|the following)\b",
    r"\bclassify the following\b",
    r"\btranslate the following\b",
    r"\b(nightly|daily|weekly|scheduled|periodic) (run|job|report|digest|sync)\b",
    r"\bbulk\b",
    r"\bpipeline\b",
    r"\bno (user|human) (interaction|input)\b",
    r"\boutput (only )?(json|csv|structured)\b",
]
_INTERACTIVE_MARKERS = [
    r"\bthe user (will|may|might|can) (ask|say|request|provide)\b",
    r"\brespond to the user\b",
    r"\bask (the user|clarifying|follow-?up)\b",
    r"\bconversation(al)?\b",
    r"\bchat(bot|ting)?\b",
    r"\bmulti-?turn\b",
    r"\bgreet\b",
    r"\breal-?time\b",
    r"\bwhile the (user|customer) waits\b",
    r"\bassist the (user|customer) with their\b",
]
_BATCH_RE = [re.compile(p, re.IGNORECASE) for p in _BATCH_MARKERS]
_INTERACTIVE_RE = [re.compile(p, re.IGNORECASE) for p in _INTERACTIVE_MARKERS]


def extract_system_prompt(obs_input: Any) -> Optional[str]:
    """Best-effort system-prompt extraction from a Langfuse observation input.

    Handles: JSON string, {"messages": [...]}, bare message list, and
    OpenAI-style {"role": "system", "content": ...} entries (content may be
    a string or a list of content parts with "text" fields).
    """
    try:
        data = obs_input
        if isinstance(data, str):
            try:
                data = json.loads(data)
            except Exception:
                return None
        if isinstance(data, dict) and "messages" in data:
            data = data["messages"]
        if not isinstance(data, list):
            return None
        for msg in data:
            if not isinstance(msg, dict) or msg.get("role") != "system":
                continue
            content = msg.get("content")
            if isinstance(content, str) and content.strip():
                return content
            if isinstance(content, list):
                texts = [
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and isinstance(p.get("text"), str)
                ]
                joined = "\n".join(t for t in texts if t).strip()
                if joined:
                    return joined
        return None
    except Exception:
        return None


def prompt_signal(system_prompt: Optional[str]) -> tuple[Optional[float], dict]:
    """Score batch-likeness of a system prompt via structural markers.

    Graded: starts neutral (0.5); each batch marker pulls up, each
    interactive marker pulls down harder (interactive evidence is a stronger
    disqualifier than batch evidence is a qualifier). None when no prompt or
    no markers at all (no evidence either way).
    """
    if not system_prompt or not system_prompt.strip():
        return None, {"reason": "no_system_prompt"}
    try:
        batch_hits = [p.pattern for p in _BATCH_RE if p.search(system_prompt)]
        inter_hits = [p.pattern for p in _INTERACTIVE_RE if p.search(system_prompt)]
        if not batch_hits and not inter_hits:
            return None, {"reason": "no_markers"}
        score = 0.5 + 0.2 * len(batch_hits) - 0.3 * len(inter_hits)
        score = min(max(score, 0.0), 1.0)
        return round(score, 4), {
            "batch_markers": len(batch_hits),
            "interactive_markers": len(inter_hits),
        }
    except Exception as exc:
        logger.debug("prompt_signal: error: %s", exc)
        return None, {"reason": "error"}


# --- keyword (legacy signal, now weighted not gating) -------------------------

def keyword_signal(usecase: str, signals: list[str]) -> float:
    """1.0 when the usecase contains any async signal keyword, else 0.0."""
    usecase_lower = (usecase or "").lower()
    return 1.0 if any(s in usecase_lower for s in signals) else 0.0


# --- combination --------------------------------------------------------------

def combine_signals(
    parts: dict[str, Optional[float]],
    weights: Optional[dict[str, float]] = None,
) -> Optional[float]:
    """Weighted mean over signals that produced a value; weights renormalize
    over available signals. None when nothing produced a value."""
    w = weights or DEFAULT_WEIGHTS
    avail = {k: v for k, v in parts.items() if v is not None and k in w}
    if not avail:
        return None
    total_w = sum(w[k] for k in avail)
    if total_w <= 0:
        return None
    return round(sum(v * w[k] for k, v in avail.items()) / total_w, 4)


# --- C. LLM-as-judge (last resort, env-flagged, cached) -----------------------

_CLASSIFIER_SYSTEM = (
    "You classify LLM workloads for a FinOps platform. Given an agent's system "
    "prompt, decide whether the workload is BATCHABLE (latency-insensitive: "
    "offline pipelines, scheduled reports, bulk document processing — no human "
    "is waiting on each response) or INTERACTIVE (a human waits: chat, support, "
    "copilots). Respond with ONLY a JSON object: "
    '{"batchable_probability": <float 0.0-1.0>, "reasoning": "<one sentence>"}'
)

# OPA (gateway hook 1) requires the six tags on every call — internal
# machinery must comply. ae.project is "default" (not a real tenant project)
# so this internal spend is still visible in cost/optimization views under
# its own agent_name, rather than invisible.
_INTERNAL_TAGS = [
    "ae.project:default",
    "ae.environment:internal",
    "ae.team:aep-platform",
    "ae.feature:batch-classifier",
    "ae.usecase:batch-candidate-classify",
    "ae.agent_name:aep-batch-classifier",
]

_CACHE_TTL_SECONDS = 6 * 3600
_llm_cache: dict[str, tuple[float, float]] = {}  # prompt_hash -> (score, expires_at)
_MAX_PROMPT_CHARS = 8000


def llm_classifier_enabled() -> bool:
    return os.environ.get("BATCH_LLM_CLASSIFIER_ENABLED", "false").lower() in ("1", "true", "yes")


def _prompt_hash(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8", errors="ignore")).hexdigest()


async def llm_classify(
    litellm_client: Optional[httpx.AsyncClient],
    system_prompt: str,
) -> Optional[float]:
    """Classify a distinct system prompt via the gateway. Returns
    batchable-probability in [0,1], or None on any failure (fail-open).

    Cached in-process by prompt sha256 for _CACHE_TTL_SECONDS — the rule runs
    hourly and distinct system prompts are few, so re-judging every cycle
    would be pure waste.
    """
    if litellm_client is None or not system_prompt:
        return None
    key = _prompt_hash(system_prompt)
    now = time.monotonic()
    cached = _llm_cache.get(key)
    if cached and cached[1] > now:
        return cached[0]
    try:
        model = os.environ.get("AEP_BATCH_CLASSIFIER_MODEL", "tier-low")
        resp = await litellm_client.post(
            "/chat/completions",
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": _CLASSIFIER_SYSTEM},
                    {"role": "user", "content": system_prompt[:_MAX_PROMPT_CHARS]},
                ],
                # no "temperature" -- gpt-5.6-* Azure deployments reject non-default temperature.
                "max_tokens": 200,
                "cache": {"no-cache": True},
                "metadata": {"tags": list(_INTERNAL_TAGS)},
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"]["content"]
        match = re.search(r"\{.*\}", content, re.DOTALL)
        if not match:
            return None
        prob = float(json.loads(match.group(0))["batchable_probability"])
        prob = min(max(prob, 0.0), 1.0)
        _llm_cache[key] = (prob, now + _CACHE_TTL_SECONDS)
        return prob
    except Exception as exc:
        logger.warning("llm_classify: classification failed: %s", exc)
        return None
