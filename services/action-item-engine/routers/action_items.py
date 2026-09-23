"""Aggregator for the /action-items and /projects surfaces.

This module used to hold everything in 1,408 lines. ADR-0010 Phase 3 split it
into feature-first domain packages; this file now only mounts them, so the
`/action-items` prefix lives in exactly one place.

  eval_gate  2 endpoints  (GET /eval-check, POST /{item_id}/trigger-eval)
  lifecycle  7 endpoints  (system-prompt, list, history, detail, apply, dismiss, revert)
  projects   2 endpoints  (mounted separately at /projects)

⚠️  ORDER IS LOAD-BEARING: eval_gate is included FIRST because lifecycle's
`/{item_id}` would otherwise swallow the literal `/action-items/eval-check`.
Inside lifecycle, `/system-prompt` and `/history` are likewise declared before
`/{item_id}`. A test asserts every literal route still precedes the
parameterized one.
"""
from __future__ import annotations

from fastapi import APIRouter

from domains.eval_gate.router import router as eval_gate_router
from domains.lifecycle.router import router as lifecycle_router
from domains.projects.router import projects_router  # noqa: F401  (re-exported for main.py)

router = APIRouter()

router.include_router(eval_gate_router)
router.include_router(lifecycle_router)
