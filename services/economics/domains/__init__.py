"""Feature-first domain packages for the economics service (ADR-0010).

Each subpackage owns one product capability end to end: its router, and
(as Phase 2 continues) its compute and read-model code. Cross-domain
helpers live in ``domains/_shared.py``.
"""
