"""Feature-first domain packages for the Action-Item Engine (ADR-0010).

Each subpackage owns one capability. `eval_gate` is deliberately its own
package: it holds the invariant that no cost lever ships without a fresh
quality score.
"""
