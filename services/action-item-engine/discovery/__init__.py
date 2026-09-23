"""Agent-discovery package (ADR-0014) — no-SDK dynamic agent/project registration.

Periodically infers the six ``ae.*`` tags for untagged traffic purely from
Langfuse traces (heuristics first, LLM fallback), persists the
fingerprint→tags mapping in ``discovered_agents`` (computed once, never
re-derived), backfills tags onto already-ingested traces, and feeds the
gateway discovery-stamp hook via Control Plane.
"""
from __future__ import annotations
