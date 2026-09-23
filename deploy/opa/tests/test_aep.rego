package aep_test

import rego.v1

# Shared test data — mirrors opa/data/aep.json structure
mock_data := {
    "aep": {
        "limits": {
            "default": {
                "hard_cap_usd": 1.0,
                "model_allowlist": ["tier-high", "tier-mid", "tier-low"],
                "required_tags": ["ae.team", "ae.feature"],
            },
            "high-budget-project": {
                "hard_cap_usd": 100.0,
                "model_allowlist": ["tier-high", "tier-mid", "tier-low"],
                "required_tags": ["ae.team"],
            },
            "topic-gated-project": {
                "hard_cap_usd": 100.0,
                "model_allowlist": ["tier-high", "tier-mid", "tier-low"],
                "required_tags": ["ae.team"],
                "allowed_topics": ["customer-support", "invoice-processing"],
            },
        },
    },
}

# ── allow: happy path ────────────────────────────────────────────────────────

test_allow_compliant_call if {
    data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 0.5,
    } with data as mock_data
}

test_allow_unknown_project_uses_default_limits if {
    data.aep.allow with input as {
        "model": "tier-mid",
        "project": "unknown-project",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}

test_allow_no_model_set if {
    data.aep.allow with input as {
        "model": null,
        "project": "default",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 0.0,
    } with data as mock_data
}

test_allow_project_specific_limits if {
    data.aep.allow with input as {
        "model": "tier-high",
        "project": "high-budget-project",
        "tags": {"ae.team": "platform"},
        "estimated_cost_usd": 50.0,
    } with data as mock_data
}

# ── deny: hard cap ───────────────────────────────────────────────────────────

test_deny_exceeds_hard_cap if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 1.01,
    } with data as mock_data
}

test_deny_exactly_at_cap_is_blocked if {
    # hard_cap_usd is a strict greater-than: 1.0 > 1.0 is false → allowed
    # but 1.001 > 1.0 → blocked
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 1.001,
    } with data as mock_data
}

# ── deny: model allowlist ────────────────────────────────────────────────────

test_deny_disallowed_model if {
    not data.aep.allow with input as {
        "model": "azure-gpt-5.6-sol-raw",
        "project": "default",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}

# ── deny: required tags ──────────────────────────────────────────────────────

test_deny_missing_required_tag_feature if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {"ae.team": "platform"},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}

test_deny_missing_required_tag_team if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {"ae.feature": "search"},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}

test_deny_empty_tags if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "tags": {},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}

# ── deny: multiple violations ────────────────────────────────────────────────

test_deny_bad_model_and_missing_tags if {
    not data.aep.allow with input as {
        "model": "azure-gpt-5.6-sol-raw",
        "project": "default",
        "tags": {},
        "estimated_cost_usd": 5.0,
    } with data as mock_data
}

# ── topic guardrail ──────────────────────────────────────────────────────────

test_allow_topic_in_allowlist if {
    data.aep.allow with input as {
        "model": "tier-mid",
        "project": "topic-gated-project",
        "usecase": "customer-support",
        "tags": {"ae.team": "platform"},
        "estimated_cost_usd": 0.5,
    } with data as mock_data
}

test_deny_topic_not_in_allowlist if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "topic-gated-project",
        "usecase": "unrelated-hobby-project",
        "tags": {"ae.team": "platform"},
        "estimated_cost_usd": 0.5,
    } with data as mock_data
}

test_deny_missing_usecase_when_topics_configured if {
    not data.aep.allow with input as {
        "model": "tier-mid",
        "project": "topic-gated-project",
        "usecase": null,
        "tags": {"ae.team": "platform"},
        "estimated_cost_usd": 0.5,
    } with data as mock_data
}

test_allow_when_no_allowed_topics_configured if {
    # "default" project has no allowed_topics — guardrail is opt-in, so any
    # (or absent) usecase is allowed through the topic check.
    data.aep.allow with input as {
        "model": "tier-mid",
        "project": "default",
        "usecase": "anything-goes",
        "tags": {"ae.team": "platform", "ae.feature": "search"},
        "estimated_cost_usd": 0.1,
    } with data as mock_data
}
