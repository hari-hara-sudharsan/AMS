/**
 * Shared fetch helper for all dashboard → backend proxy routes.
 * Guards against non-JSON responses (plain-text 500s, 429 rate limits)
 * so the dashboard never crashes with "Unexpected token 'I'" SyntaxErrors.
 *
 * proxyFetch      — strict: propagates upstream errors as-is (use for critical routes like action-items)
 * proxyFetchSafe  — lenient: returns HTTP 200 with null body on any error (use for metrics routes so the
 *                   browser never logs "Failed to load resource" for optional/background services)
 */
const LOCAL_SERVICE_DEFAULTS: Record<string, string> = {
  ECONOMICS_SERVICE_URL: 'http://127.0.0.1:8001',
  AIE_SERVICE_URL: 'http://127.0.0.1:8002',
  ACTION_ITEM_ENGINE_URL: 'http://127.0.0.1:8002',
  CONTROL_PLANE_URL: 'http://127.0.0.1:8003',
  COMPRESSOR_URL: 'http://127.0.0.1:8004',
}

for (const [key, value] of Object.entries(LOCAL_SERVICE_DEFAULTS)) {
  process.env[key] ||= value
}

export function serviceBase(key: keyof typeof LOCAL_SERVICE_DEFAULTS): string {
  const value = process.env[key]?.trim()
  if (!value) return LOCAL_SERVICE_DEFAULTS[key]
  try {
    return new URL(value).toString()
  } catch {
    return LOCAL_SERVICE_DEFAULTS[key]
  }
}

/**
 * Upstream fetch timeout in milliseconds.
 *
 * Guards the dashboard against backend DB-pool starvation: when a service hangs
 * (observed 30–90s), the proxy would otherwise hang the browser request for the
 * same duration. Set via env var `PROXY_UPSTREAM_TIMEOUT_MS` (default 15000).
 * Read per-call so operators can tune it without a rebuild.
 */
function upstreamTimeoutMs(): number {
  const ms = Number(process.env.PROXY_UPSTREAM_TIMEOUT_MS ?? 15000)
  return Number.isFinite(ms) && ms > 0 ? ms : 15000
}

type FetchResult =
  | { ok: true; resp: globalThis.Response }
  | { ok: false; timedOut: boolean }

async function doFetch(url: string, init?: RequestInit, timeoutMs = upstreamTimeoutMs()): Promise<FetchResult> {
  // AbortSignal.timeout gives us an unref'd timer that fires TimeoutError on abort.
  const timeoutSignal = AbortSignal.timeout(timeoutMs)
  const signal = init?.signal
    ? AbortSignal.any([timeoutSignal, init.signal])
    : timeoutSignal
  try {
    const resp = await fetch(url, {
      method: init?.method ?? 'GET',
      headers: { 'X-AEP-API-Key': process.env.AEP_API_KEY!, ...(init?.headers ?? {}) },
      body: init?.body,
      cache: 'no-store',
      signal,
    })
    return { ok: true, resp }
  } catch (err) {
    const timedOut =
      timeoutSignal.aborted ||
      (err instanceof Error && err.name === 'TimeoutError')
    return { ok: false, timedOut }
  }
}

async function jsonOrText(resp: globalThis.Response): Promise<Response> {
  // No-content success (e.g. DELETE → 204): nothing to parse, propagate as-is.
  if (resp.status === 204) return new Response(null, { status: 204 })
  const ct = resp.headers.get('content-type') ?? ''
  // Read as text first — body can only be consumed once, and resp.json()
  // throws SyntaxError on empty bodies which bypasses outer try/catch in some
  // Next.js 15 server-action contexts.
  const text = await resp.text()
  if (!ct.includes('application/json')) {
    return Response.json(
      { error: text.slice(0, 200) || 'Backend error' },
      { status: resp.status >= 400 ? resp.status : 502 },
    )
  }
  if (!text.trim()) {
    return Response.json(
      { error: 'Empty response from backend' },
      { status: resp.status >= 400 ? resp.status : 502 },
    )
  }
  try {
    return Response.json(JSON.parse(text), { status: resp.status })
  } catch {
    return Response.json(
      { error: text.slice(0, 200) },
      { status: resp.status >= 400 ? resp.status : 502 },
    )
  }
}

export async function proxyFetch(url: string, init?: RequestInit): Promise<Response> {
  const result = await doFetch(url, init)
  if (!result.ok) {
    if (result.timedOut) {
      return Response.json({ error: 'upstream timeout' }, { status: 504 })
    }
    return Response.json({ error: 'Backend unreachable' }, { status: 503 })
  }
  return jsonOrText(result.resp)
}

/** Returns HTTP 200 with null body when the upstream is down, times out, or returns an error. */
export async function proxyFetchSafe(url: string, timeoutMs?: number): Promise<Response> {
  const result = await doFetch(url, undefined, timeoutMs)
  if (!result.ok || !result.resp.ok) return Response.json(null, { status: 200 })
  try {
    return await jsonOrText(result.resp)
  } catch {
    // A proxy response may terminate while streaming or decompression is in
    // progress. Metrics callers treat null as unavailable data, not a page error.
    return Response.json(null, { status: 200 })
  }
}
