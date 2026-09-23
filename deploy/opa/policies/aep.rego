package aep

import rego.v1

# Default deny — must satisfy all sub-rules to allow
default allow := false

allow if {
    not exceeds_hard_cap
    model_allowed
    tags_compliant
    topic_allowed
}

# ── Hard cap ─────────────────────────────────────────────────────────────────
# Blocks call if estimated_cost_usd exceeds project or default limit.
# Control Plane can push per-project limits via PUT /v1/data/aep/limits.

exceeds_hard_cap if {
    project := input.project
    limit := data.aep.limits[project].hard_cap_usd
    input.estimated_cost_usd > limit
}

exceeds_hard_cap if {
    not data.aep.limits[input.project]
    limit := data.aep.limits["default"].hard_cap_usd
    input.estimated_cost_usd > limit
}

# ── Model allowlist ───────────────────────────────────────────────────────────
# Call must target a model in the project or default allowlist.

model_allowed if {
    allowed := data.aep.limits[input.project].model_allowlist
    input.model == allowed[_]
}

model_allowed if {
    not data.aep.limits[input.project]
    allowed := data.aep.limits["default"].model_allowlist
    input.model == allowed[_]
}

# Allow when model not set (litellm will use router default)
model_allowed if {
    not input.model
}

# ── Required tags ─────────────────────────────────────────────────────────────
# Call must carry all tags declared in required_tags for the project.

tags_compliant if {
    required := data.aep.limits[input.project].required_tags
    every tag in required {
        input.tags[tag]
    }
}

tags_compliant if {
    not data.aep.limits[input.project]
    required := data.aep.limits["default"].required_tags
    every tag in required {
        input.tags[tag]
    }
}

# Allow when no required_tags configured
tags_compliant if {
    project := input.project
    not data.aep.limits[project].required_tags
    not data.aep.limits["default"].required_tags
}

# ── Topic guardrail ────────────────────────────────────────────────────────
# Call's declared business usecase (ae.usecase tag) must be in the project's
# (or default) allowed_topics list. Blocks agent traffic used for
# non-business-related purposes. Rule-based against the already-required
# ae.usecase tag — no LLM classification call, so it fits the same tight
# OPA_TIMEOUT_SECONDS budget as the other rules.

topic_allowed if {
    allowed := data.aep.limits[input.project].allowed_topics
    input.usecase == allowed[_]
}

topic_allowed if {
    not data.aep.limits[input.project]
    allowed := data.aep.limits["default"].allowed_topics
    input.usecase == allowed[_]
}

# Allow when no allowed_topics configured (project hasn't opted into the guardrail)
topic_allowed if {
    project := input.project
    not data.aep.limits[project].allowed_topics
    not data.aep.limits["default"].allowed_topics
}
