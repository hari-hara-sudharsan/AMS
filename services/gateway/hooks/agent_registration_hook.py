"""Auto-register agents in CP on first LLM call per (project, feature) pair.

Fire-and-forget POST to CP /agents/upsert. Never blocks the LLM call.
In-memory set prevents redundant registrations within a process lifetime.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional, Union

import httpx

logger = logging.getLogger(__name__)

_CP_URL = os.environ.get("CONTROL_PLANE_URL", "http://localhost:8003")
_MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "")
_TIMEOUT = 2.0

try:
    from litellm.integrations.custom_logger import CustomLogger as _CustomLogger
    _LITELLM_AVAILABLE = True
except ImportError:
    _CustomLogger = object  # type: ignore[assignment,misc]
    _LITELLM_AVAILABLE = False


def _extract_system_prompt(messages: list) -> Optional[str]:
    for msg in messages:
        if isinstance(msg, dict) and msg.get("role") == "system":
            content = msg.get("content", "")
            if isinstance(content, list):
                return " ".join(
                    p.get("text", "") for p in content
                    if isinstance(p, dict) and p.get("type") == "text"
                )
            return str(content) if content else None
    return None


class AEPAgentRegistrationLogger(_CustomLogger):
    """Registers (project, feature) pairs in CP on first call.

    _seen: pairs registered (with or without system_prompt) — prevents flooding CP.
    _prompt_seen: pairs where system_prompt was successfully captured — allows
        a later call to fill in system_prompt if the first registration had none.
    """

    def __init__(self):
        self._seen: set[tuple[str, str]] = set()
        self._prompt_seen: set[tuple[str, str]] = set()

    async def _register(self, project_key: str, agent_key: str, system_prompt: Optional[str], model: Optional[str]) -> None:
        cp_url = os.environ.get("CONTROL_PLANE_URL", _CP_URL)
        master_key = os.environ.get("LITELLM_MASTER_KEY", _MASTER_KEY)
        try:
            async with httpx.AsyncClient(base_url=cp_url, timeout=_TIMEOUT) as client:
                await client.post(
                    "/agents/upsert",
                    json={
                        "project_key": project_key,
                        "agent_key": agent_key,
                        "system_prompt": system_prompt,
                        "model": model,
                    },
                    headers={"X-AEP-Master-Key": master_key},
                )
        except Exception as exc:
            logger.debug("agent_registration: upsert failed (non-blocking): %s", exc)

    async def async_pre_call_hook(
        self,
        user_api_key_dict,
        cache,
        data: dict,
        call_type: str,
    ) -> Optional[Union[Exception, str, dict]]:
        # LiteLLM's proxy passes the route type ("acompletion") for chat
        # completions; the sync SDK path passes "completion". Accept both.
        if call_type not in ("completion", "acompletion"):
            return data

        metadata = data.get("metadata", {})
        raw_tags = metadata.get("tags", {}) if isinstance(metadata, dict) else {}
        if isinstance(raw_tags, list):
            tags: dict = {}
            for t in raw_tags:
                if isinstance(t, str) and ":" in t:
                    k, _, v = t.partition(":")
                    tags[k] = v
        else:
            tags = raw_tags if isinstance(raw_tags, dict) else {}
        project_key = tags.get("ae.project", "")
        agent_key = tags.get("ae.feature", "")

        if not project_key or not agent_key:
            return data

        pair = (project_key, agent_key)
        messages = data.get("messages", [])
        system_prompt = _extract_system_prompt(messages) if isinstance(messages, list) else None
        model = data.get("model")

        if pair not in self._seen:
            self._seen.add(pair)
            if system_prompt:
                self._prompt_seen.add(pair)
            asyncio.ensure_future(self._register(project_key, agent_key, system_prompt, model))
        elif system_prompt and pair not in self._prompt_seen:
            # Pair registered without system_prompt — capture it now
            self._prompt_seen.add(pair)
            asyncio.ensure_future(self._register(project_key, agent_key, system_prompt, model))

        return data


aep_agent_registration_logger = AEPAgentRegistrationLogger()
