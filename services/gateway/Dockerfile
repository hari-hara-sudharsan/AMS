# Full custom AEP gateway image.
#
# Built FROM the stock LiteLLM proxy image rather than pip-installing litellm,
# because:
#   * litellm 1.90.0 (final) is NOT published on PyPI (only ...rc1) — the stock
#     image is the canonical source of that build.
#   * the stock image already ships litellm[proxy] 1.90.0 (valkey-semantic cache
#     + Gemini-3 model/pricing support), a generated prisma client, httpx and
#     redis — exactly the combo proven working on litellm-proxy-vm.
# We just bake in the AEP gateway code (callbacks/hooks/routers) on top.
#
# PINNED BASE (do not revert to ghcr.io/berriai/litellm-database:main-latest):
# main-latest is a MUTABLE tag — every rebuild used to pull a different LiteLLM
# with a different Prisma migration set, and LiteLLM's v1 migration recovery
# ("diff-and-force", litellm-proxy-extras utils.py::_resolve_all_migrations)
# force-syncs the WHOLE shared litellm_aep database to schema.prisma, DROPPING
# every non-LiteLLM table (all AEP/Alembic tables) on a bad redeploy.
# The pin freezes the migration set; bump it DELIBERATELY by importing a new
# tag via `az acr import` and updating this line (see knowledge/concepts/gateway.md).
FROM cneplatformacr.azurecr.io/base/litellm-database:pinned-20260721

# redis[asyncio] backs the valkey-semantic cache client + AEP hooks. It is
# normally present in the stock image; reinstall is a cheap no-op safety net.
# asyncpg is REQUIRED by hooks/cache_control_hook.py::_load_from_postgres —
# without it every worker fails the startup config load and per-feature
# cache/override/compression settings exist only in the worker that received
# the /internal/*/update call.
#
# The stock image ships NO pip binary (runtime venv at /app/.venv, uv-built),
# so a bare `pip install` fails the build (or silently never ran). Bootstrap
# pip via ensurepip into the runtime venv (`python` resolves to
# /app/.venv/bin/python) and install with it.
RUN python -m ensurepip --upgrade >/dev/null 2>&1 || true
RUN python -m pip install --no-cache-dir "redis[asyncio]" >/dev/null 2>&1 || true
RUN python -m pip install --no-cache-dir asyncpg

# Copy the AEP gateway package so litellm can import the custom hook chain.
# The config lives at /app/gateway/, which LiteLLM adds to sys.path, so the
# callbacks resolve by their short module paths:
#   hooks.opa_hook.aep_opa_logger
#   hooks.agent_registration_hook.aep_agent_registration_logger
#   routers.route_quality_gate.aep_router_logger
#   callbacks.aep_gateway_logger
COPY services/gateway/ /app/gateway/

ENV PYTHONPATH=/app
ENV PYTHONUNBUFFERED=1

# Mount the AEP /internal/* cache-control router at proxy startup. general_settings
# custom_router is NOT honored by upstream litellm.load_config, so without this the
# router never registers and Control Plane apply/revert pushes 404. This startup
# hook is the supported extension point. Baked here so it survives any redeploy.
#
# IMPORTANT: the import path MUST be "hooks.cache_control_hook" — the SAME name
# the proxy_config callbacks use (/app/gateway is on sys.path) — NOT
# "gateway.hooks.cache_control_hook". A different name makes Python import the
# file twice -> two separate state-dict copies -> the /internal/* router writes
# to one copy while the hooks read the other and every lever silently no-ops.
# The module also carries a sys.modules alias guard against this, but keep the
# canonical name here regardless.
ENV LITELLM_WORKER_STARTUP_HOOKS=hooks.cache_control_hook:mount_internal_router

EXPOSE 4000

# Pass the FULL custom gateway config to the stock image's litellm entrypoint
# (tier routing + OPA + quality router + attribution/guardrail/compression +
# Langfuse + valkey-semantic cache). Mirrors the working `docker run ... --config`
# invocation used on litellm-proxy-vm.
#
# --use_v2_migration_resolver (REQUIRED — data-loss guard): boot-time schema
# sync still runs `prisma migrate deploy`, but failures (P3005/P3009/P3018) are
# recovered by baselining/marking-applied ONLY. It never executes the v1
# "diff-and-force" recovery that DROPs all non-LiteLLM tables in the shared DB
# (this wiped AEP data + alembic_version on gateway redeploys).
CMD ["--config", "/app/gateway/proxy_config.remote.yaml", "--port", "4000", "--host", "0.0.0.0", "--use_v2_migration_resolver"]
