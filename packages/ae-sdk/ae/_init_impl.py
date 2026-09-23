"""Implementation of ae.init() — the SDK entry point.

ae.init() does three things:
  1. Sets OPENAI_BASE_URL and OPENAI_API_KEY env vars so all OpenAI-compatible
     clients automatically route through the LiteLLM proxy (D-06).
  2. Sets Langfuse env vars so LiteLLM's native langfuse callback can connect
     to Langfuse Cloud without additional config (GW-03, D-05).
  3. Stores the full AEPConfig in the module-level ContextVar for use by
     @task decorator, guardrail checks, and CLI commands.

IMPORTANT: ae.init() must be called BEFORE any LLM client construction.
OpenAI SDK reads OPENAI_BASE_URL at client construction time.
"""

from __future__ import annotations

import os
from typing import Any

from ae._config import AEPConfig, GuardrailConfig, set_config


def init(
    project: str,
    env: str,
    api_key: str,
    gateway_url: str = "http://localhost:4000",
    control_plane_url: str | None = None,
    langfuse_public_key: str | None = None,
    langfuse_secret_key: str | None = None,
    langfuse_host: str = "https://cloud.langfuse.com",
    default_tags: dict[str, Any] | None = None,
    guardrail: GuardrailConfig | None = None,
) -> AEPConfig:
    """Route all LLM calls through AEP LiteLLM proxy.

    Sets OPENAI_BASE_URL and OPENAI_API_KEY so any OpenAI-compatible
    client (OpenAI SDK, LangChain, LlamaIndex, CrewAI, AutoGen) routes
    through the proxy automatically — no code changes beyond this call.

    Args:
        project: Tenant/project identifier. Used as ae.project tag on all traces.
        env: Deployment environment (prod, staging, dev). Used as ae.environment tag.
        api_key: LiteLLM virtual key for this project. Scoped per project per GW-02.
        gateway_url: LiteLLM proxy base URL. Defaults to http://localhost:4000.
        langfuse_public_key: Langfuse Cloud public key (pk-lf-...). Sets env var.
        langfuse_secret_key: Langfuse Cloud secret key (sk-lf-...). Sets env var.
        langfuse_host: Langfuse instance URL. Defaults to cloud.langfuse.com.
        default_tags: Dict of default tags applied to all tasks from this init.
            Common keys: team, user_segment.
        guardrail: Per-task guardrail config (max_iterations, max_cost_usd).

    Returns:
        AEPConfig — the stored configuration (useful for testing/inspection).
    """
    # --- Step 1: Rewrite LLM client base URL (D-06) ---
    # OPENAI_BASE_URL is read by OpenAI SDK at client construction time.
    # LiteLLM is OpenAI-compatible so this routes all calls through the proxy.
    os.environ["OPENAI_BASE_URL"] = gateway_url
    os.environ["OPENAI_API_KEY"] = api_key

    # --- Step 1b: Trust the OS cert store (corporate TLS-inspecting proxies) ---
    # Behind a proxy like Zscaler, Python's bundled certifi store doesn't trust
    # the injected corporate CA, so httpx (Langfuse v4) raises
    # CERTIFICATE_VERIFY_FAILED. truststore uses the OS store (which has the CA).
    # Best-effort: no-op if truststore isn't installed or already injected.
    try:
        import truststore
        truststore.inject_into_ssl()
    except Exception:
        pass

    # --- Step 2: Set Langfuse env vars (GW-03, D-05) ---
    # LiteLLM's native `langfuse` callback reads these to connect to Langfuse Cloud.
    # Setting them here so ae.init() is the single configuration call.
    if langfuse_public_key is not None:
        os.environ["LANGFUSE_PUBLIC_KEY"] = langfuse_public_key
    if langfuse_secret_key is not None:
        os.environ["LANGFUSE_SECRET_KEY"] = langfuse_secret_key
    # Set both: LANGFUSE_BASE_URL (v4 primary) and LANGFUSE_HOST (v4 fallback)
    os.environ["LANGFUSE_BASE_URL"] = langfuse_host
    os.environ["LANGFUSE_HOST"] = langfuse_host

    # --- Step 3: Store full AEPConfig for task context use ---
    resolved_cp_url = (
        control_plane_url
        or os.environ.get("AEP_CONTROL_PLANE_URL")
        or "http://localhost:8003"
    )
    config = AEPConfig(
        project=project,
        env=env,
        api_key=api_key,
        gateway_url=gateway_url,
        control_plane_url=resolved_cp_url,
        langfuse_public_key=langfuse_public_key,
        langfuse_secret_key=langfuse_secret_key,
        langfuse_host=langfuse_host,
        default_tags=default_tags or {},
        guardrail=guardrail,
    )
    set_config(config)

    # --- Step 4: Self-register the project (zero-setup, ADR adoption-friction) ---
    # Blocking best-effort so the project row exists before any task entry fires
    # an agent upsert. Failures are swallowed inside register_project.
    from ae._registration import register_project
    register_project(
        cp_url=resolved_cp_url,
        api_key=api_key,
        project_key=project,
        name=project,
    )

    return config
