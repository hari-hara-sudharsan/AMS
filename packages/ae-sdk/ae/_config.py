"""AEP SDK configuration dataclass."""

from __future__ import annotations

import contextvars
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel


class GuardrailConfig(BaseModel):
    """Per-task guardrail thresholds (D-08: local enforcement only)."""
    max_tokens_per_task: int | None = None
    max_iterations: int | None = None
    max_cost_usd: float | None = None
    on_breach: str = "abort"  # "abort" | "warn"


@dataclass
class AEPConfig:
    """Global SDK configuration set by ae.init().

    All fields map directly to ae.init() parameters (SDK-01).
    """
    project: str
    env: str
    api_key: str
    gateway_url: str = "http://localhost:4000"
    control_plane_url: str = "http://localhost:8003"
    langfuse_public_key: str | None = None
    langfuse_secret_key: str | None = None
    langfuse_host: str = "https://cloud.langfuse.com"
    default_tags: dict[str, Any] = field(default_factory=dict)
    guardrail: GuardrailConfig | None = None


# Module-level ContextVar for the active AEP config
_AEP_CONFIG: contextvars.ContextVar[AEPConfig | None] = contextvars.ContextVar(
    "_AEP_CONFIG", default=None
)


def get_config() -> AEPConfig | None:
    """Return the active AEPConfig set by ae.init(), or None."""
    return _AEP_CONFIG.get()


def set_config(config: AEPConfig) -> contextvars.Token:
    """Store the AEPConfig. Returns the ContextVar token."""
    return _AEP_CONFIG.set(config)
