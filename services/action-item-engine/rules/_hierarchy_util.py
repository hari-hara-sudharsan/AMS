"""Shared parent/child observation-hierarchy helpers for multi-agent rules.

Langfuse's observation model already carries ``parent_observation_id``
(``parentObservationId``) — it is simply unused by the rest of the codebase, which
collapses straight to trace-level aggregates. These helpers group observations
back into their trace-local parent/child trees without any new SDK tagging or
economics-service ingestion change (see rules/multi_agent_context_optimization.py,
rules/multi_agent_orchestration_optimization.py, rules/swarm_duplicate_work_detection.py).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class ObservationNode:
    obs: Any
    obs_id: Optional[str]
    parent_id: Optional[str]
    start_time: Any
    input_tokens: int
    output_tokens: int
    input_text: Optional[str]
    output_text: Optional[str]
    children: list["ObservationNode"] = field(default_factory=list)


def _get(obs, *names: str) -> Any:
    for name in names:
        val = getattr(obs, name, None)
        if val is not None:
            return val
    metadata = getattr(obs, "metadata", None)
    if isinstance(metadata, dict):
        for name in names:
            val = metadata.get(name)
            if val is not None:
                return val
    return None


def _text(value: Any) -> Optional[str]:
    """Serialize Langfuse structured input/output for evidence display."""
    if isinstance(value, str):
        return value
    if isinstance(value, (dict, list)):
        try:
            return json.dumps(value, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return str(value)
    return None


def build_trace_trees(observations: list) -> dict[str, list[ObservationNode]]:
    """Group observations by trace_id and reconstruct parent/child trees.

    Returns {trace_id: [root_nodes]} — each root is a top-level observation with no
    parent (or whose parent isn't present in this window); its .children are the
    reconstructed sub-agent hops/spawns. Observations missing an id or trace_id are
    dropped (can't be placed in a tree).
    """
    by_trace: dict[str, dict[str, ObservationNode]] = {}

    for obs in observations:
        trace_id = _get(obs, "trace_id")
        metadata = getattr(obs, "metadata", None)
        if isinstance(metadata, dict):
            trace_id = metadata.get("trace_id") or trace_id
        obs_id = (
            metadata.get("generation_id")
            if isinstance(metadata, dict) and metadata.get("generation_id")
            else _get(obs, "id", "observation_id")
        )
        if not trace_id or not obs_id:
            continue
        parent_id = _get(obs, "parent_observation_id", "parentObservationId")
        usage = getattr(obs, "usage_details", None) or {}
        input_text = _text(getattr(obs, "input", None))
        output_text = _text(getattr(obs, "output", None))
        node = ObservationNode(
            obs=obs,
            obs_id=str(obs_id),
            parent_id=str(parent_id) if parent_id else None,
            start_time=_get(obs, "start_time", "startTime"),
            input_tokens=int(usage.get("input") or 0) if isinstance(usage, dict) else 0,
            output_tokens=int(usage.get("output") or 0) if isinstance(usage, dict) else 0,
            input_text=input_text,
            output_text=output_text,
        )
        by_trace.setdefault(str(trace_id), {})[node.obs_id] = node

    trees: dict[str, list[ObservationNode]] = {}
    for trace_id, nodes in by_trace.items():
        roots: list[ObservationNode] = []
        for node in nodes.values():
            if node.parent_id and node.parent_id in nodes:
                nodes[node.parent_id].children.append(node)
            else:
                roots.append(node)
        # Deterministic ordering for hop-sequence comparisons.
        for node in nodes.values():
            node.children.sort(key=lambda n: (n.start_time is None, n.start_time))
        roots.sort(key=lambda n: (n.start_time is None, n.start_time))
        trees[trace_id] = roots
    return trees


def iter_hop_chains(roots: list[ObservationNode]) -> list[list[ObservationNode]]:
    """Return every root→...→leaf path (a sequential "hop chain") in this trace's tree.

    A trace with only a single hop (root, no children) yields one 1-element chain —
    callers should filter for len(chain) >= 2 to isolate genuine multi-hop traces.
    """
    chains: list[list[ObservationNode]] = []

    def _walk(node: ObservationNode, path: list[ObservationNode]) -> None:
        path = path + [node]
        if not node.children:
            chains.append(path)
            return
        for child in node.children:
            _walk(child, path)

    for root in roots:
        _walk(root, [])
    return chains


def iter_sibling_groups(roots: list[ObservationNode]) -> list[list[ObservationNode]]:
    """Return every set of ≥2 sibling nodes (same parent) across this trace's tree.

    Used to detect concurrently-spawned sub-agents doing potentially duplicate work.
    """
    groups: list[list[ObservationNode]] = []

    def _walk(node: ObservationNode) -> None:
        if len(node.children) >= 2:
            groups.append(list(node.children))
        for child in node.children:
            _walk(child)

    for root in roots:
        _walk(root)
    return groups
