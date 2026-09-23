"""Heuristic tag inference for agent discovery (ladder step 1, ADR-0014).

Deterministic, zero-cost inference of the six ``ae.*`` tags from a trace's
system prompt + gateway capture signals (``ae.client_host`` / ``ae.client_ip``
/ ``ae.key_alias`` / ``ae.user_agent``). Anything that cannot be resolved
confidently is left ``None`` so the LLM fallback (step 2) fills it.

Demo verticals are deliberately distinct domains (healthcare, banking, …), so
lexicon scoring is a strong signal; ``ae.team`` is the weakest tag (clients
never expose org charts) and gets a plausible domain-derived label flagged
with low confidence.
"""
from __future__ import annotations

import fnmatch
import ipaddress
import json
import os
import re
from typing import Optional

# ---------------------------------------------------------------------------
# Domain lexicons — demo verticals. Each domain carries: match keywords,
# a plausible owning team, and feature keyword→label pairs.
# ---------------------------------------------------------------------------
DOMAIN_LEXICONS: dict[str, dict] = {
    "healthcare": {
        "keywords": [
            "patient", "clinical", "diagnosis", "medical", "symptom", "physician",
            "hospital", "prescription", "hipaa", "triage", "care plan", "ehr",
            "medication", "nurse", "icd-10", "radiology", "discharge",
        ],
        "team": "clinical-ops",
        "features": [
            (("triage", "symptom"), "patient-triage"),
            (("intake", "registration", "appointment"), "patient-intake"),
            (("claim", "billing", "coding", "icd"), "medical-coding"),
            (("summar", "discharge", "note"), "clinical-summaries"),
            (("prescription", "medication", "drug"), "medication-review"),
        ],
        "default_feature": "clinical-assistant",
    },
    "banking": {
        "keywords": [
            "bank", "loan", "credit", "transaction", "account balance", "fraud",
            "payment", "mortgage", "interest rate", "kyc", "aml", "underwriting",
            "wire transfer", "overdraft", "fico", "compliance officer",
        ],
        "team": "risk",
        "features": [
            (("fraud", "suspicious", "aml"), "fraud-detection"),
            (("loan", "mortgage", "underwrit", "credit score"), "loan-underwriting"),
            (("kyc", "onboard", "identity"), "kyc-onboarding"),
            (("support", "customer", "balance", "dispute"), "customer-support"),
            (("statement", "summar", "report"), "financial-reporting"),
        ],
        "default_feature": "banking-assistant",
    },
    "insurance": {
        "keywords": [
            "insurance", "policy", "claim", "premium", "deductible", "coverage",
            "adjuster", "actuar", "policyholder", "underwriter",
        ],
        "team": "claims",
        "features": [
            (("claim", "adjust"), "claims-processing"),
            (("quote", "premium", "pricing"), "policy-quoting"),
            (("underwrit", "risk assess"), "underwriting"),
        ],
        "default_feature": "insurance-assistant",
    },
    "retail": {
        "keywords": [
            "product", "cart", "order", "shipping", "inventory", "catalog",
            "sku", "return", "refund", "recommendation", "shopper", "checkout",
        ],
        "team": "commerce",
        "features": [
            (("recommend", "suggest"), "product-recommendations"),
            (("order", "shipping", "track", "return", "refund"), "order-support"),
            (("inventory", "stock", "sku"), "inventory-management"),
            (("description", "catalog", "listing"), "catalog-enrichment"),
        ],
        "default_feature": "retail-assistant",
    },
    "travel": {
        "keywords": [
            "flight", "hotel", "booking", "itinerary", "travel", "reservation",
            "airline", "destination", "trip", "passport", "visa", "airport",
            "fare", "layover", "boarding",
        ],
        "team": "travel-ops",
        "features": [
            (("visa", "passport", "entry requirement"), "entry-compliance"),
            (("audit", "ledger", "reconcil"), "booking-audit"),
            (("digest",), "itinerary-digest"),
            (("transfer", "airport"), "airport-transfers"),
            (("fare", "cabin", "upgrade", "award"), "fare-advisory"),
            (("itinerary", "plan", "trip"), "trip-planning"),
            (("cancel", "refund", "change"), "booking-support"),
            (("book", "reservation"), "booking-assistant"),
        ],
        "default_feature": "travel-assistant",
    },
    "legal": {
        "keywords": [
            "contract", "legal", "clause", "attorney", "compliance", "regulation",
            "litigation", "counsel", "gdpr", "liability", "nda",
        ],
        "team": "legal-ops",
        "features": [
            (("contract", "clause", "nda"), "contract-review"),
            (("compliance", "regulation", "gdpr"), "compliance-review"),
        ],
        "default_feature": "legal-assistant",
    },
    "education": {
        "keywords": [
            "student", "tutor", "lesson", "curriculum", "homework", "quiz",
            "teacher", "learning", "grade", "exam",
        ],
        "team": "learning",
        "features": [
            (("tutor", "explain", "teach"), "tutoring"),
            (("quiz", "exam", "assess", "grade"), "assessment"),
        ],
        "default_feature": "education-assistant",
    },
}

# Usecase inference: instruction verbs / demanded output shape → task type.
_USECASE_RULES: list[tuple[tuple[str, ...], str]] = [
    (("summarize", "summarise", "summary", "tl;dr", "condense"), "summarization"),
    (("extract", "return json", "output json", "structured", "parse", "fields"), "extraction"),
    (("classify", "categorize", "categorise", "route", "label", "triage"), "classification"),
    (("translate", "translation"), "translation"),
    (("write", "draft", "compose", "generate a", "create a"), "generation"),
    (("review", "analyze", "analyse", "assess", "evaluate", "audit"), "analysis"),
    (("answer", "question", "help", "assist", "respond", "support"), "qa"),
]

# Agent-name extraction from role declarations (checked in order).
_AGENT_NAME_PATTERNS = [
    re.compile(r"your name is\s+([A-Za-z0-9 _\-]{2,60})", re.IGNORECASE),
    re.compile(r"you are\s+(?:the\s+|an?\s+)?([A-Za-z0-9 _\-]{2,60}?)(?:\.|,|;| who| that| responsible| for| specializ| tasked|$)", re.IGNORECASE),
    re.compile(r"act as\s+(?:the\s+|an?\s+)?([A-Za-z0-9 _\-]{2,60}?)(?:\.|,|;|$)", re.IGNORECASE),
    re.compile(r"^\s*role\s*:\s*([A-Za-z0-9 _\-]{2,60})", re.IGNORECASE | re.MULTILINE),
]

_ENV_KEYWORDS = [
    (("prod", "production", "live"), "production"),
    (("stg", "staging", "preprod", "pre-prod"), "staging"),
    (("uat", "qa", "test"), "testing"),
    (("dev", "development", "local", "localhost", "sandbox"), "development"),
]


def slugify(text: str, max_len: int = 48) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:max_len].rstrip("-") or "unknown"


def detect_domain(system_prompt: str) -> Optional[str]:
    """Return the best-scoring domain (>=2 keyword hits) or None."""
    text = system_prompt.lower()
    best, best_hits = None, 0
    for domain, spec in DOMAIN_LEXICONS.items():
        hits = sum(1 for kw in spec["keywords"] if kw in text)
        if hits > best_hits:
            best, best_hits = domain, hits
    return best if best_hits >= 2 else None


def extract_agent_name(system_prompt: str) -> Optional[str]:
    for pattern in _AGENT_NAME_PATTERNS:
        m = pattern.search(system_prompt)
        if m:
            name = m.group(1).strip()
            # Reject over-generic captures ("helpful assistant" alone is fine
            # as a name of last resort, but bare articles/fillers are not).
            if name and name.lower() not in ("assistant", "ai", "helpful", "you"):
                return slugify(name)
    return None


def infer_feature(system_prompt: str, domain: Optional[str]) -> Optional[str]:
    if not domain:
        return None
    text = system_prompt.lower()
    for keywords, label in DOMAIN_LEXICONS[domain]["features"]:
        if any(kw in text for kw in keywords):
            return label
    return DOMAIN_LEXICONS[domain]["default_feature"]


def infer_usecase(system_prompt: str, user_message: Optional[str] = None) -> Optional[str]:
    text = system_prompt.lower()
    for keywords, label in _USECASE_RULES:
        if any(kw in text for kw in keywords):
            return label
    if user_message:
        low = user_message.lower()
        for keywords, label in _USECASE_RULES:
            if any(kw in low for kw in keywords):
                return label
    return None


def _env_url_map() -> dict[str, str]:
    raw = os.environ.get("AEP_ENV_URL_MAP", "")
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        return {}


def infer_environment(
    client_host: Optional[str],
    client_ip: Optional[str],
    key_alias: Optional[str] = None,
) -> tuple[str, float]:
    """Infer ae.environment from infra signals only. Returns (env, confidence).

    Ladder: explicit AEP_ENV_URL_MAP (host glob or CIDR) → hostname/alias
    keywords → IP class (private/loopback → development) → 'production'.
    """
    mapping = _env_url_map()
    for pattern, env in mapping.items():
        if client_host and fnmatch.fnmatch(client_host.lower(), pattern.lower()):
            return env, 0.95
        if client_ip:
            try:
                if ipaddress.ip_address(client_ip) in ipaddress.ip_network(pattern, strict=False):
                    return env, 0.95
            except ValueError:
                pass

    for signal in (client_host, key_alias):
        if not signal:
            continue
        low = signal.lower()
        for keywords, env in _ENV_KEYWORDS:
            if any(kw in low for kw in keywords):
                return env, 0.8

    if client_ip:
        try:
            addr = ipaddress.ip_address(client_ip)
            if addr.is_loopback or addr.is_private:
                return "development", 0.6
        except ValueError:
            pass

    return "production", 0.4


def infer_project(
    key_alias: Optional[str],
    domain: Optional[str],
    fingerprint: str,
    stamped_project: Optional[str] = None,
) -> tuple[str, float]:
    """Project = tenant boundary. Key alias wins; then a pre-stamped non-fallback
    ae.project (the gateway's fallback layer derives it from the key alias at
    request time, so it carries the same tenant signal); else domain slug +
    fingerprint suffix (unique by design — prevents two unaliased tenants in the
    same domain from colliding, at the cost of fragmentation)."""
    if key_alias:
        return slugify(key_alias), 0.9
    if stamped_project:
        return slugify(stamped_project), 0.85
    if domain:
        return f"{domain}-{fingerprint[:6]}", 0.5
    return f"discovered-{fingerprint[:8]}", 0.3


def infer_team(key_alias: Optional[str], domain: Optional[str]) -> tuple[Optional[str], float]:
    """Weakest tag: alias segment → domain-derived owning team → None."""
    if key_alias:
        parts = [p for p in re.split(r"[-_. ]", key_alias) if p]
        # Middle segment of e.g. "acme-payments-prod" is the org unit.
        if len(parts) >= 3:
            return slugify(parts[1]), 0.5
    if domain:
        return DOMAIN_LEXICONS[domain]["team"], 0.4
    return None, 0.0


def classify_heuristic(
    fingerprint: str,
    system_prompt: str,
    capture: dict,
    user_message: Optional[str] = None,
) -> tuple[dict, dict]:
    """Run the full heuristic ladder.

    ``capture`` holds gateway signals ({"ae.client_host": ..., "ae.client_ip":
    ..., "ae.key_alias": ...}). Returns ``(tags, provenance)`` where unresolved
    tags are absent from ``tags`` (LLM fallback fills them) and provenance maps
    each resolved tag to {"source": "heuristic", "confidence": float}.
    """
    domain = detect_domain(system_prompt)
    key_alias = capture.get("ae.key_alias")

    tags: dict[str, str] = {}
    prov: dict[str, dict] = {}

    def _set(key: str, value: Optional[str], confidence: float) -> None:
        if value:
            tags[key] = value
            prov[key] = {"source": "heuristic", "confidence": round(confidence, 2)}

    env, env_conf = infer_environment(
        capture.get("ae.client_host"), capture.get("ae.client_ip"), key_alias
    )
    _set("ae.environment", env, env_conf)

    project, proj_conf = infer_project(
        key_alias, domain, fingerprint, stamped_project=capture.get("ae.project")
    )
    _set("ae.project", project, proj_conf)

    team, team_conf = infer_team(key_alias, domain)
    _set("ae.team", team, team_conf)

    _set("ae.feature", infer_feature(system_prompt, domain), 0.7 if domain else 0.0)
    _set("ae.usecase", infer_usecase(system_prompt, user_message), 0.6)
    _set("ae.agent_name", extract_agent_name(system_prompt), 0.75)

    if domain:
        prov["_domain"] = {"source": "heuristic", "value": domain}
    return tags, prov
