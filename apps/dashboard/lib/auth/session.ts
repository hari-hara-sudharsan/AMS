/**
 * Stateless signed-session cookie (HMAC-SHA256 over a base64url JSON payload).
 *
 * Uses the Web Crypto API (globalThis.crypto.subtle) + TextEncoder + btoa/atob
 * ONLY, so the exact same code runs in both the Edge runtime (middleware) and
 * the Node.js runtime (API routes). Do NOT import Node's `crypto`, `pg`, or
 * `bcryptjs` here — that would break the Edge middleware bundle.
 *
 * Secret comes from AUTH_SESSION_SECRET. A weak dev fallback is used only when
 * unset so local dev works; production MUST set a strong secret.
 */
const COOKIE = 'aep_session'
const MAX_AGE_SECONDS = 60 * 60 * 8 // 8 hours

export interface SessionData {
  sub: string // user_id
  email: string
  admin: boolean
  exp: number // epoch seconds
}

function secretBytes(): Uint8Array {
  const s = process.env.AUTH_SESSION_SECRET || 'dev-insecure-secret-change-me-in-production'
  return new TextEncoder().encode(s)
}

/**
 * Copy any Uint8Array into a fresh ArrayBuffer-backed buffer. Web Crypto's
 * BufferSource requires ArrayBuffer (not the wider ArrayBufferLike that
 * TextEncoder/Uint8Array now carry under TS 5.7+), so this keeps the crypto
 * calls type-safe without casts, in both the Edge and Node runtimes.
 */
function buf(view: Uint8Array): ArrayBuffer {
  const copy = new Uint8Array(view.byteLength)
  copy.set(view)
  return copy.buffer
}

async function hmacKey(): Promise<CryptoKey> {
  return crypto.subtle.importKey(
    'raw',
    buf(secretBytes()),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign', 'verify'],
  )
}

function b64urlEncode(bytes: Uint8Array): string {
  let bin = ''
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i])
  return btoa(bin).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
}

function b64urlDecode(str: string): Uint8Array {
  const pad = str.length % 4 === 0 ? '' : '='.repeat(4 - (str.length % 4))
  const bin = atob(str.replace(/-/g, '+').replace(/_/g, '/') + pad)
  const bytes = new Uint8Array(bin.length)
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i)
  return bytes
}

export async function createSessionToken(data: Omit<SessionData, 'exp'>): Promise<string> {
  const payload: SessionData = { ...data, exp: Math.floor(Date.now() / 1000) + MAX_AGE_SECONDS }
  const json = b64urlEncode(new TextEncoder().encode(JSON.stringify(payload)))
  const key = await hmacKey()
  const sig = await crypto.subtle.sign('HMAC', key, buf(new TextEncoder().encode(json)))
  return `${json}.${b64urlEncode(new Uint8Array(sig))}`
}

export async function verifySessionToken(token: string | undefined | null): Promise<SessionData | null> {
  if (!token) return null
  const dot = token.indexOf('.')
  if (dot <= 0) return null
  const json = token.slice(0, dot)
  const sig = token.slice(dot + 1)
  try {
    const key = await hmacKey()
    const valid = await crypto.subtle.verify(
      'HMAC',
      key,
      buf(b64urlDecode(sig)),
      buf(new TextEncoder().encode(json)),
    )
    if (!valid) return null
    const data = JSON.parse(new TextDecoder().decode(b64urlDecode(json))) as SessionData
    if (!data || typeof data.exp !== 'number' || data.exp < Math.floor(Date.now() / 1000)) {
      return null
    }
    return data
  } catch {
    return null
  }
}

export const SESSION_COOKIE = COOKIE
export const SESSION_MAX_AGE = MAX_AGE_SECONDS
