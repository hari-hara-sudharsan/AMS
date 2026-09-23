"""AEP OPA pre-call hook — policy enforcement via Open Policy Agent sidecar.

Implements LiteLLM CustomLogger.async_pre_call_hook to enforce Rego policies
before every LLM completion call. OPA evaluates four rule families:

  1. Hard cap: blocks call if estimated_cost_usd > project or default limit
  2. Model allowlist: blocks call if model not in project or default allowlist
  3. Required tags: blocks call if mandatory tags (ae.team, ae.feature) missing
  4. Topic guardrail: blocks call if the declared ae.usecase tag isn't in the
     project's (or default) allowed_topics list — opt-in per project; a
     project with no allowed_topics configured allows any/no usecase through.

Fail behavior:
  - allow=false from OPA  → raise PolicyDeniedError (fail-closed, hard block)
  - OPA timeout/network   → fail-open with warning log (OPA outage ≠ gateway down)

Timeout: 0.5s. OPA is a local sidecar; anything slower indicates infra problem.

OPA_URL: read from env var OPA_URL (default http://opa:8181 for Docker).
Injectable for local dev: OPA_URL=http://localhost:8181.

Control Plane can push per-project overrides via:
  PUT http://opa:8181/v1/data/aep/limits
  body: {"default": {...}, "project-slug": {...}}
"""
from __future__ import annotations

import logging
import os
from typing import Optional, Union

import httpx

logger = logging.getLogger(__name__)

_OPA_URL = os.environ.get("OPA_URL", "http://opa:8181")
_OPA_TIMEOUT = float(os.environ.get("OPA_TIMEOUT_SECONDS", "0.05"))
# B3: on OPA outage, default fail-OPEN (an OPA blip must not take the gateway
# down) but log at ERROR so it is alertable. Set OPA_FAIL_CLOSED=true to block
# calls when the policy engine is unavailable (strict budget/policy enforcement).
_OPA_FAIL_CLOSED = os.environ.get("OPA_FAIL_CLOSED", "false").lower() in {"1", "true", "yes"}


def _estimate_cost_usd(data: dict) -> float:
    """Best-effort pre-call cost estimate so the OPA hard cap can actually fire.

    Previously the hook always sent 0.0, so `estimated_cost_usd > limit` was never
    true and the hard cap was dead. We estimate from the prompt tokens + max_tokens
    using LiteLLM's own pricing tables; returns 0.0 if it can't be computed.
    """
    try:
        import litellm  # gateway runs on LiteLLM, so this is available
        model = data.get("model") or ""
        messages = data.get("messages") or []
        prompt_tokens = litellm.token_counter(model=model, messages=messages)
        completion_tokens = int(data.get("max_tokens") or 0)
        p_cost, c_cost = litellm.cost_per_token(
            model=model, prompt_tokens=prompt_tokens, completion_tokens=completion_tokens
        )
        return float(p_cost) + float(c_cost)
    except Exception:  # noqa: BLE001 — estimate is best-effort, never break the call path
        return 0.0


try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger
    from litellm.exceptions import PermissionDeniedError as _PermissionDeniedError

    _LITELLM_AVAILABLE = True
except ImportError:
    logger.warning("gateway/hooks/opa_hook.py: litellm not installed; hook is a no-op stub")
    _CustomLogger = object  # type: ignore[assignment,misc]

    class _PermissionDeniedError(Exception):  # type: ignore[no-redef]
        def __init__(self, message="", model="", llm_provider="", **_):
            super().__init__(message)

    _LITELLM_AVAILABLE = False


# Public alias so tests can import without litellm installed
PolicyDeniedError = _PermissionDeniedError


def _policy_denied_error(message: str, model: str) -> Exception:
    response = httpx.Response(
        status_code=403,
        request=httpx.Request("POST", "http://aep-opa/v1/data/aep/allow"),
    )
    try:
        return PolicyDeniedError(
            message=message,
            model=model,
            llm_provider="aep-opa",
            response=response,
        )
    except TypeError:
        return PolicyDeniedError(
            message=message,
            model=model,
            llm_provider="aep-opa",
        )


def _normalize_tags(metadata: dict) -> dict[str, str]:
    tags_dict = metadata.get("tags_dict")
    if isinstance(tags_dict, dict):
        return {str(key): str(value) for key, value in tags_dict.items()}

    tags = metadata.get("tags", {})
    if isinstance(tags, dict):
        return {str(key): str(value) for key, value in tags.items()}

    if isinstance(tags, list):
        normalized: dict[str, str] = {}
        for tag in tags:
            if not isinstance(tag, str) or ":" not in tag:
                continue
            key, value = tag.split(":", 1)
            normalized[key] = value
        return normalized

    return {}


class AEPOPALogger(_CustomLogger):
    """LiteLLM CustomLogger that enforces OPA policies before every completion call.

    Registered via litellm_settings.callbacks in proxy_config.yaml.
    Must be listed first in callbacks so policy runs before router/compression hooks.
    """

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        """Evaluate OPA policy. Raise PolicyDeniedError to block; return data to allow."""
        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        metadata = data.get("metadata", {})
        metadata = metadata if isinstance(metadata, dict) else {}
        tags = _normalize_tags(metadata)

        input_doc = {
            "model": data.get("model"),
            "project": tags.get("ae.project", "default"),
            "tags": tags,
            # Topic guardrail signal: the declared business usecase for this call.
            # None when the (required) ae.usecase tag is missing — the Rego
            # topic_allowed rule denies on a missing usecase only when the
            # project has actually configured an allowed_topics list.
            "usecase": tags.get("ae.usecase"),
            # B3: prefer a caller-supplied estimate; otherwise compute one from the
            # request so the hard cap can actually enforce (was hardcoded 0.0 → dead).
            "estimated_cost_usd": (
                float(metadata["estimated_cost_usd"])
                if isinstance(metadata.get("estimated_cost_usd"), (int, float))
                and metadata["estimated_cost_usd"] > 0
                else _estimate_cost_usd(data)
            ),
        }

        opa_url = os.environ.get("OPA_URL", _OPA_URL)
        try:
            client = self._get_client()
            resp = await client.post(
                f"{opa_url}/v1/data/aep/allow",
                json={"input": input_doc},
            )
            resp.raise_for_status()
            result = resp.json()
        except httpx.TimeoutException:
            if _OPA_FAIL_CLOSED:
                logger.error("opa_hook: OPA timeout (%.2fs) — failing CLOSED, call blocked", _OPA_TIMEOUT)
                raise _policy_denied_error(
                    message="AEP policy engine timed out — call blocked (fail-closed).",
                    model=data.get("model"),
                )
            logger.error(
                "opa_hook: OPA sidecar timeout (%.2fs) — failing OPEN, call ALLOWED "
                "(set OPA_FAIL_CLOSED=true to block on outage)", _OPA_TIMEOUT,
            )
            return data
        except Exception as exc:
            if _OPA_FAIL_CLOSED:
                logger.error("opa_hook: OPA unreachable (%s) — failing CLOSED, call blocked", exc)
                raise _policy_denied_error(
                    message="AEP policy engine unavailable — call blocked (fail-closed).",
                    model=data.get("model"),
                )
            logger.error("opa_hook: OPA unreachable (%s) — failing OPEN, call ALLOWED", exc)
            return data

        # B3: default to DENY on a malformed/unexpected OPA response — a policy
        # engine we can't read must not silently allow (was default True).
        allowed: bool = result.get("result", False)
        if not allowed:
            project = input_doc["project"]
            model = input_doc["model"] or "(unset)"
            usecase = input_doc["usecase"] or "(unset)"
            tag_keys = list(tags.keys())
            logger.warning(
                "opa_hook: policy DENIED project=%s model=%s usecase=%s tags=%s",
                project,
                model,
                usecase,
                tag_keys,
            )
            raise _policy_denied_error(
                message=f"AEP policy denied call — project={project} model={model} usecase={usecase}. "
                "Check model allowlist, required tags, allowed topics, and hard cap config.",
                model=model,
            )

        logger.debug(
            "opa_hook: policy ALLOWED project=%s model=%s",
            input_doc["project"],
            input_doc["model"],
        )
        return data

    def _get_client(self) -> httpx.AsyncClient:
        client = getattr(self, "_client", None)
        if client is None:
            client = httpx.AsyncClient(timeout=_OPA_TIMEOUT)
            self._client = client
        return client


# Module-level instance referenced by proxy_config.yaml dot-notation:
# callbacks: ["gateway.hooks.opa_hook.aep_opa_logger", ...]
aep_opa_logger = AEPOPALogger()
