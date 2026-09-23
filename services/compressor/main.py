"""AEP Compressor Sidecar — LLMLingua-2 prompt compression service.

Provides POST /compress endpoint for offline action-item creation preview
and optionally online LiteLLM pre-call hook usage.

Port: 8004
Primary:  microsoft/llmlingua-2-xlm-roberta-large-meetingbank
Fallback: LiteLLM proxy (any model configured there, default gemini-2.5-flash)
          when LLMLingua-2 model unavailable or fails.

CRITICAL: result["ratio"] from PromptCompressor is a STRING like "2.0x".
          ratio_achieved is computed as compressed_tokens / max(origin_tokens, 1).
          NEVER use result["ratio"] for the numeric field.

CRITICAL: compress_prompt is CPU-bound; always call via run_in_executor to
          avoid blocking the async event loop.
"""
from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

logger = logging.getLogger(__name__)

LITELLM_URL: str = os.environ.get("LITELLM_URL", "http://localhost:4000")
LITELLM_MASTER_KEY: str = os.environ.get("LITELLM_MASTER_KEY", "")
# Model used for the LLM compression fallback (when LLMLingua-2 is unavailable).
# Calls the LiteLLM gateway; default to the low tier so it follows the gateway's
# provider routing (Azure gpt-5.6-luna) instead of a hard-coded Gemini model.
# COMPRESS_MODEL env overrides; GEMINI_MODEL kept for backward compatibility.
COMPRESS_MODEL: str = os.environ.get("COMPRESS_MODEL", os.environ.get("GEMINI_MODEL", "tier-low"))

# Behind a TLS-inspecting proxy (e.g. Zscaler) Python's certifi bundle does not
# trust the corporate CA root. truststore uses the OS trust store (which includes
# the Zscaler root), so httpx can verify the HTTPS gateway cert. Falls back to
# httpx's default verification when truststore is unavailable.
try:
    import ssl as _ssl
    import truststore as _truststore
    _SSL_VERIFY: object = _truststore.SSLContext(_ssl.PROTOCOL_TLS_CLIENT)
except Exception:  # pragma: no cover - truststore optional
    _SSL_VERIFY = True

try:
    from llmlingua import PromptCompressor as _PromptCompressor
    _LLMLINGUA_AVAILABLE = True
except Exception:
    _PromptCompressor = None  # type: ignore[assignment]
    _LLMLINGUA_AVAILABLE = False
    logger.info("compressor: llmlingua unavailable — GPU/local model path disabled; LiteLLM fallback will be used")


# ---------------------------------------------------------------------------
# Request / Response schemas  (D-03 contract)
# ---------------------------------------------------------------------------

class CompressRequest(BaseModel):
    text: str
    target_ratio: float = 0.5


# ---------------------------------------------------------------------------
# Anti-fabrication phrase protection
#
# LLMLingua-2 compresses at the token level and doesn't understand semantics —
# it can strip the imperative framing ("rather than inventing") off an
# instruction while keeping the factual remainder ("mark missing"), which
# flips a guardrail into a much weaker statement. force_tokens preserves the
# exact substring verbatim through compression. Kept as plain substrings, not
# regex/NLP, to stay predictable and cheap to extend.
# ---------------------------------------------------------------------------

_ANTI_FABRICATION_PATTERNS: list[str] = [
    "rather than inventing",
    "do not invent",
    "do not fabricate",
    "explicitly mark it as missing",
    "mark as missing",
    "do not assume",
    "do not guess",
    "only use",
]


def _detect_force_phrases(text: str) -> list[str]:
    """Return the subset of _ANTI_FABRICATION_PATTERNS present in text (case-insensitive)."""
    lowered = text.lower()
    return [p for p in _ANTI_FABRICATION_PATTERNS if p in lowered]


class CompressResponse(BaseModel):
    compressed_text: str
    original_tokens: int
    compressed_tokens: int
    ratio_achieved: float
    fallback_used: bool = False


# ---------------------------------------------------------------------------
# Lifespan — model is loaded once at startup; stored on app.state
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Load PromptCompressor and optionally LiteLLM httpx client before yielding.

    LLMLingua-2: if model unavailable (not cached / no network / 403 from HuggingFace),
    service starts in degraded mode — /compress falls back to LiteLLM proxy.

    LiteLLM fallback: activated when LITELLM_URL and LITELLM_MASTER_KEY are set.
    The proxy handles model routing (tier-low, etc.) without needing
    a local API key. If both are unavailable, /compress returns 503.

    Download the LLMLingua-2 model:
      huggingface-cli download microsoft/llmlingua-2-xlm-roberta-large-meetingbank
    """
    # LLMLingua-2: only attempt if the package is installed (optional gpu dep)
    app.state.compressor = None
    if _LLMLINGUA_AVAILABLE:
        logger.info("compressor: loading microsoft/llmlingua-2-xlm-roberta-large-meetingbank ...")
        # TRANSFORMERS_OFFLINE=1 prevents HuggingFace from making network requests.
        # If the model is not in local cache the constructor fails immediately
        # instead of retrying 5× over the network (slow on corporate/Zscaler networks).
        os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
        os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
        try:
            app.state.compressor = _PromptCompressor(
                model_name="microsoft/llmlingua-2-xlm-roberta-large-meetingbank",
                use_llmlingua2=True,
                device_map="cpu",
            )
            logger.info("compressor: model loaded")
        except Exception as exc:
            logger.warning("compressor: model load failed — starting in degraded mode: %s", exc)
    else:
        logger.info("compressor: llmlingua not installed — skipping model load, using LiteLLM fallback")

    # LiteLLM fallback client — route compression through the proxy so no local API key needed
    app.state.litellm_client = None
    if LITELLM_URL and LITELLM_MASTER_KEY:
        app.state.litellm_client = httpx.AsyncClient(
            base_url=LITELLM_URL,
            headers={"Authorization": f"Bearer {LITELLM_MASTER_KEY}"},
            timeout=float(os.environ.get("COMPRESSOR_LLM_TIMEOUT", "120")),
            verify=_SSL_VERIFY,
        )
        logger.info("compressor: LiteLLM fallback ready (url=%s model=%s)", LITELLM_URL, COMPRESS_MODEL)
    else:
        logger.warning("compressor: LITELLM_URL or LITELLM_MASTER_KEY not set — LiteLLM fallback disabled")

    yield

    if app.state.litellm_client:
        await app.state.litellm_client.aclose()
    logger.info("compressor: lifespan shutdown")


# ---------------------------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------------------------

app = FastAPI(
    title="AEP Compressor Sidecar",
    version="0.2.0",
    description="LLMLingua-2 prompt compression — D-03 contract. LiteLLM proxy fallback when model unavailable.",
    lifespan=lifespan,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _approx_tokens(text: str) -> int:
    """Approximate token count from word count (1 token ≈ 0.75 words)."""
    return max(1, int(len(text.split()) / 0.75))


async def _llm_fallback_compress(
    litellm_client: httpx.AsyncClient,
    text: str,
    target_ratio: float,
    force_phrases: list[str] | None = None,
) -> CompressResponse:
    """Compress text via LiteLLM proxy when LLMLingua-2 is unavailable or fails.

    Calls the proxy's /chat/completions endpoint (OpenAI-compatible).
    Token counts are approximated from word counts — no exact tokenizer available.
    """
    target_pct = max(10, min(90, int(target_ratio * 100)))
    prompt = (
        f"Shorten the following text to approximately {target_pct}% of its original length "
        f"by removing filler words, redundancy, and verbose phrasing. "
        f"Preserve all key information, facts, instructions, and technical details. "
        f"CRITICAL: Keep the exact same format and writing style as the input — prose stays prose, "
        f"lists stay lists. Do NOT convert to JSON, YAML, bullet points, or any other format. "
    )
    if force_phrases:
        phrase_list = "; ".join(force_phrases)
        prompt += (
            f"CRITICAL: preserve these exact instructions verbatim, do not shorten or "
            f"paraphrase them: {phrase_list}. "
        )
    prompt += (
        f"Return ONLY the shortened text with no explanation, preamble, or commentary.\n\n"
        f"TEXT TO SHORTEN:\n{text}"
    )

    try:
        resp = await litellm_client.post(
            "/v1/chat/completions",
            json={
                "model": COMPRESS_MODEL,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "You are a lossless text compressor. Your only job is to shorten text "
                            "by removing redundant words and phrases. You NEVER reformat, restructure, "
                            "or convert text to JSON, YAML, or bullet points. You output only the "
                            "shortened text, preserving its original style and format exactly."
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                # no "temperature" -- the tier-low Azure deployment (gpt-5.6-luna) is a
                # reasoning-style model that rejects any non-default temperature.
                "response_format": {"type": "text"},
                # Tagged under the "default" project (not a real tenant project) so
                # this internal machinery's spend is still visible in cost/optimization
                # views under its own agent_name, rather than invisible.
                "metadata": {
                    "tags": [
                        "ae.project:default",
                        "ae.environment:internal",
                        "ae.team:aep-platform",
                        "ae.feature:compression",
                        "ae.usecase:llmlingua-fallback",
                        "ae.agent_name:llmlingua-compressor",
                    ]
                },
            },
        )
        resp.raise_for_status()
        compressed_text = resp.json()["choices"][0]["message"]["content"].strip()
    except Exception as exc:
        logger.exception("LiteLLM fallback compress failed")
        raise HTTPException(status_code=503, detail=f"LiteLLM fallback failed: {exc}") from exc

    original_tokens = _approx_tokens(text)
    compressed_tokens = _approx_tokens(compressed_text)
    ratio_achieved = compressed_tokens / max(original_tokens, 1)

    return CompressResponse(
        compressed_text=compressed_text,
        original_tokens=original_tokens,
        compressed_tokens=compressed_tokens,
        ratio_achieved=ratio_achieved,
        fallback_used=True,
    )


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/health")
async def health(request: Request):
    """Liveness probe — also reports which compression engine is active."""
    return {
        "status": "ok",
        "llmlingua2_loaded": request.app.state.compressor is not None,
        "llm_fallback_ready": request.app.state.litellm_client is not None,
        "active_engine": (
            "llmlingua2" if request.app.state.compressor is not None
            else "litellm" if request.app.state.litellm_client is not None
            else "none"
        ),
    }


@app.post("/compress", response_model=CompressResponse)
async def compress(body: CompressRequest, request: Request):
    """Compress a prompt using LLMLingua-2, falling back to LiteLLM proxy if unavailable.

    Primary path: LLMLingua-2 via run_in_executor (CPU-bound inference).
    Fallback path: LiteLLM proxy /chat/completions when:
      - LLMLingua-2 model failed to load at startup, OR
      - compress_prompt raises during inference.

    Returns ratio_achieved as a float (compressed_tokens / origin_tokens).
    NOTE: PromptCompressor.result["ratio"] is a STRING like "2.0x" — ignored here.
    fallback_used=True signals LiteLLM was used instead of LLMLingua-2.
    """
    compressor = request.app.state.compressor
    litellm_client = request.app.state.litellm_client
    force_phrases = _detect_force_phrases(body.text)

    # --- Primary: LLMLingua-2 ---
    if compressor is not None:
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                lambda: compressor.compress_prompt(
                    context=[body.text],
                    rate=body.target_ratio,
                    force_tokens=force_phrases,
                ),
            )

            origin_tokens: int = result["origin_tokens"]
            compressed_tokens: int = result["compressed_tokens"]
            ratio_achieved: float = compressed_tokens / max(origin_tokens, 1)

            return CompressResponse(
                compressed_text=result["compressed_prompt"],
                original_tokens=origin_tokens,
                compressed_tokens=compressed_tokens,
                ratio_achieved=ratio_achieved,
                fallback_used=False,
            )
        except Exception as exc:
            logger.warning(
                "compress_prompt raised %s — attempting LiteLLM fallback", exc
            )

    # --- Fallback: LiteLLM proxy ---
    if litellm_client is not None:
        logger.info("compressor: using LiteLLM fallback (model=%s)", COMPRESS_MODEL)
        return await _llm_fallback_compress(litellm_client, body.text, body.target_ratio, force_phrases)

    # --- Both unavailable ---
    raise HTTPException(
        status_code=503,
        detail=(
            "Compressor unavailable. "
            "LLMLingua-2 model not loaded and LiteLLM proxy not configured. "
            "Set LITELLM_URL and LITELLM_MASTER_KEY, or download the model: "
            "huggingface-cli download microsoft/llmlingua-2-xlm-roberta-large-meetingbank"
        ),
    )
