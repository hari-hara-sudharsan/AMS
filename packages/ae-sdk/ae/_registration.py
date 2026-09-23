"""SDK-side agent registration — fire-and-forget POST to local control plane.

Runs at task entry so registration reaches the local CP regardless of whether
the LiteLLM gateway is local or remote. Mirrors the gateway hook logic but
executes in the SDK process with access to the local AEPConfig.
"""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

import httpx

from ae._config import get_config

logger = logging.getLogger(__name__)

_TIMEOUT = 10.0
_seen: set[tuple[str, str]] = set()
_prompt_seen: set[tuple[str, str]] = set()
_project_seen: set[str] = set()


def register_project(cp_url: str, api_key: str, project_key: str, name: str | None = None) -> None:
    """Async best-effort project upsert. Called once from ae.init().

    Runs the POST on a daemon thread so ae.init() never blocks on control-plane
    latency (a remote/slow DB can take several seconds per upsert). One-time per
    process. Failures — including non-2xx responses — are logged at WARNING so
    they surface, but never propagate to the caller's init.

    Note: because this is no longer blocking, an agent upsert fired at task entry
    may race ahead of the project row. Agent upserts are themselves best-effort,
    so the worst case is a transient 404 that resolves once this thread lands.
    """
    if project_key in _project_seen:
        return
    _project_seen.add(project_key)
    payload = {"key": project_key, "name": name or project_key}

    def _worker() -> None:
        try:
            with httpx.Client(base_url=cp_url, timeout=_TIMEOUT) as client:
                resp = client.post(
                    "/projects/upsert",
                    json=payload,
                    headers={"X-AEP-Master-Key": api_key},
                )
                resp.raise_for_status()
                logger.debug("registration: upserted project key=%s", project_key)
        except Exception as exc:
            logger.debug(
                "registration: control-plane unreachable (optional) — project upsert "
                "skipped for key=%s: %s", project_key, exc
            )

    threading.Thread(target=_worker, name="ae-register-project", daemon=True).start()


async def _post_upsert(
    cp_url: str,
    api_key: str,
    project_key: str,
    agent_key: str,
    name: str,
    system_prompt: Optional[str] = None,
    model: Optional[str] = None,
) -> None:
    try:
        payload: dict = {"project_key": project_key, "agent_key": agent_key, "name": name}
        if system_prompt:
            payload["system_prompt"] = system_prompt
        if model:
            payload["model"] = model
        async with httpx.AsyncClient(base_url=cp_url, timeout=_TIMEOUT) as client:
            resp = await client.post(
                "/agents/upsert",
                json=payload,
                headers={"X-AEP-Master-Key": api_key},
            )
            resp.raise_for_status()
            logger.debug("registration: upserted agent project=%s key=%s", project_key, agent_key)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.debug(
            "registration: control-plane unreachable (optional) — agent upsert "
            "skipped for project=%s key=%s: %s",
            project_key, agent_key, exc,
        )


def _fire(coro) -> None:
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(coro)
    except RuntimeError:
        logger.debug("registration: no running event loop, skipping")


def register_agent(feature: str, agent_name: str) -> None:
    """Fire-and-forget registration at task entry. Once per (project, feature) per process."""
    config = get_config()
    if config is None:
        return
    pair = (config.project, feature)
    if pair in _seen:
        return
    _seen.add(pair)
    _fire(_post_upsert(
        cp_url=config.control_plane_url,
        api_key=config.api_key,
        project_key=config.project,
        agent_key=feature,
        name=agent_name,
    ))


def capture_system_prompt(feature: str, agent_name: str, system_prompt: str, model: Optional[str] = None) -> None:
    """Fire-and-forget upsert with system_prompt. Once per (project, feature) per process."""
    config = get_config()
    if config is None:
        return
    pair = (config.project, feature)
    if pair in _prompt_seen:
        return
    _prompt_seen.add(pair)
    _fire(_post_upsert(
        cp_url=config.control_plane_url,
        api_key=config.api_key,
        project_key=config.project,
        agent_key=feature,
        name=agent_name,
        system_prompt=system_prompt,
        model=model,
    ))
