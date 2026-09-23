"""Regression test for B14: POST /scheduler/trigger must be registered exactly
once. main.py defined it twice (identical bodies); the duplicate silently
shadows the first and is a latent divergence trap.
"""
from __future__ import annotations


def test_single_scheduler_trigger_route():
    from main import app

    routes = [
        r for r in app.router.routes
        if getattr(r, "path", None) == "/scheduler/trigger"
        and "POST" in (getattr(r, "methods", set()) or set())
    ]
    assert len(routes) == 1, f"expected exactly 1 POST /scheduler/trigger, found {len(routes)}"
