"""LLM fallback classifier for agent discovery (ladder step 2, ADR-0014).

Fills the ``ae.*`` tags heuristics could not resolve. All unknown fingerprints
belonging to ONE virtual key (≈ one tenant/project) are classified in a single
chat call so project/team labels stay coherent across that client's agents.

Calls go through our own gateway (``LITELLM_URL``) tagged with
``ae.project:default`` so this internal machinery is still visible in
cost/optimization views under its own agent_name, rather than invisible.
Fail-open: any transport/parse error returns {} and the fingerprint stays
pending until the next run.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Optional

import httpx

logger = logging.getLogger(__name__)

try:
    import ssl as _ssl
    import truststore as _truststore
    _GATEWAY_SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:
    _GATEWAY_SSL_VERIFY = True

_INTERNAL_TAGS = [
    "ae.project:default",
    "ae.environment:internal",
    "ae.team:aep-platform",
    "ae.feature:agent-discovery",
    "ae.usecase:classification",
    "ae.agent_name:aep-discovery-classifier",
]

_TAG_KEYS = ("project", "team", "feature", "usecase", "agent_name")

_PROMPT_CAP = 1500  # chars of each system prompt shown to the classifier

_SYSTEM_INSTRUCTIONS = """\
You classify LLM agents for a cost-attribution platform. For each numbered \
agent system prompt you receive, infer:
- project: short kebab-case tenant/product slug (all agents in this batch \
belong to ONE client — give them all the SAME project value){project_hint}
- team: plausible owning team, kebab-case (e.g. clinical-ops, risk, commerce)
- feature: the product capability served, kebab-case (e.g. fraud-detection)
- usecase: one of summarization, extraction, classification, translation, \
generation, analysis, qa
- agent_name: short kebab-case name for the agent (e.g. claims-triage-assistant)
- confidence: 0.0-1.0 for the weakest of your answers

Reply with ONLY a JSON object: {{"agents": [{{"index": <n>, "project": ..., \
"team": ..., "feature": ..., "usecase": ..., "agent_name": ..., \
"confidence": <float>}}, ...]}}"""


def min_confidence() -> float:
    try:
        return float(os.environ.get("AEP_AGENT_DISCOVERY_MIN_CONFIDENCE", "0.6"))
    except ValueError:
        return 0.6


def _parse_response(content: str) -> dict[int, dict]:
    """Defensive parse → {index: {tag: value, confidence: float}}."""
    if not content:
        return {}
    cleaned = content.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```", 2)[1] if "```" in cleaned[3:] else cleaned[3:]
        cleaned = cleaned.removeprefix("json").strip()
    start = cleaned.find("{")
    if start == -1:
        return {}
    parsed = None
    for end in range(len(cleaned), start, -1):
        chunk = cleaned[start:end]
        if not chunk.endswith("}"):
            continue
        try:
            parsed = json.loads(chunk)
            break
        except (ValueError, TypeError):
            continue
    if not isinstance(parsed, dict):
        return {}
    agents = parsed.get("agents")
    if not isinstance(agents, list):
        return {}
    out: dict[int, dict] = {}
    for entry in agents:
        if not isinstance(entry, dict):
            continue
        try:
            idx = int(entry["index"])
        except (KeyError, ValueError, TypeError):
            continue
        result: dict = {}
        for key in _TAG_KEYS:
            val = entry.get(key)
            if isinstance(val, str) and val.strip():
                result[key] = re.sub(r"[^a-z0-9-]+", "-", val.strip().lower()).strip("-")
        try:
            result["confidence"] = max(0.0, min(1.0, float(entry.get("confidence", 0.0))))
        except (ValueError, TypeError):
            result["confidence"] = 0.0
        out[idx] = result
    return out


async def classify_batch(
    entries: list[dict],
    project_hint: Optional[str] = None,
) -> dict[str, dict]:
    """Classify unknown fingerprints of one tenant in a single LLM call.

    ``entries``: [{"fingerprint": ..., "system_prompt": ...}, ...] (same
    virtual key). ``project_hint``: heuristic project (e.g. from key alias) —
    when present the model is told to use it verbatim.

    Returns {fingerprint: {"tags": {"ae.project": ...}, "confidence": float}}
    for entries meeting the confidence floor; {} on any failure (fail-open).
    """
    if not entries:
        return {}
    gateway_url = os.environ.get("LITELLM_URL", "http://gateway:4000")
    master_key = os.environ.get("LITELLM_MASTER_KEY", "")
    model = os.environ.get("AEP_DISCOVERY_LLM_MODEL", "tier-low")

    hint = f" — use exactly: {project_hint}" if project_hint else ""
    numbered = "\n\n".join(
        f"### Agent {i}\n{e['system_prompt'][:_PROMPT_CAP]}"
        for i, e in enumerate(entries)
    )
    try:
        async with httpx.AsyncClient(
            base_url=gateway_url, timeout=60.0, verify=_GATEWAY_SSL_VERIFY
        ) as client:
            resp = await client.post(
                "/chat/completions",
                headers={"Authorization": f"Bearer {master_key}"},
                json={
                    "model": model,
                    "messages": [
                        {"role": "system", "content": _SYSTEM_INSTRUCTIONS.format(project_hint=hint)},
                        {"role": "user", "content": numbered},
                    ],
                    # NOTE: no "temperature" -- the gpt-5.6-* Azure deployments are
                    # reasoning-style models that reject any non-default temperature.
                    "max_tokens": 1000,
                    "cache": {"no-cache": True},
                    "metadata": {"tags": _INTERNAL_TAGS},
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"] or ""
    except Exception as exc:
        logger.warning("discovery: LLM classification failed (fail-open): %r", exc)
        return {}

    parsed = _parse_response(content)
    floor = min_confidence()
    results: dict[str, dict] = {}
    for i, entry in enumerate(entries):
        result = parsed.get(i)
        if not result:
            continue
        confidence = result.get("confidence", 0.0)
        if confidence < floor:
            logger.info(
                "discovery: LLM result below confidence floor (%.2f < %.2f) for fp=%s — skipped",
                confidence, floor, entry["fingerprint"][:12],
            )
            continue
        tags = {f"ae.{k}": v for k, v in result.items() if k in _TAG_KEYS}
        if project_hint:
            tags["ae.project"] = project_hint
        results[entry["fingerprint"]] = {"tags": tags, "confidence": confidence}
    return results
