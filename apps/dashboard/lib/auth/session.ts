/**
 * Stateless signed-session cookie (HMAC-SHA256 over a base64url JSON payload).
 *
 * Uses the Web Crypto API (globalThis.crypto.subtle) + TextEncoder + btoa/atob
 * ONLY, so the exact same code runs in both the Edge runtime (middleware) and
 * the Node.js runtime (API routes). Do NOT import Node's `crypto`, `pg`, or
 * `bcryptjs` here — that would break the Edge middleware bundle.
 */
import { shouldUseSampleWorkspaceAuth } from './sampleWorkspaceEnv'

const COOKIE = 'aep_session'
const MAX_AGE_SECONDS = 60 * 60 * 8 // 8 hours

/** Illustrative portfolio only — used when sample workspace auth is active. */
export const SAMPLE_WORKSPACE_SESSION_SECRET =
  'ams-sample-workspace-illustrative-session-hmac-v1'

/** Must match sampleUser.SAMPLE_AUTH_USER_ID — always signed with SAMPLE_WORKSPACE_SESSION_SECRET. */
export const SAMPLE_AUTH_USER_ID = 'b1000001-0000-4000-8000-000000000099'

const DEV_FALLBACK_SECRET = 'dev-insecure-secret-change-me-in-production'

export interface SessionData {
  sub: string // user_id
  email: string
  admin: boolean
  exp: number // epoch seconds
}

export function isSampleWorkspaceSessionMode(): boolean {
  return shouldUseSampleWorkspaceAuth()
}

/**
 * Secret used to sign new sessions (Node login route).
 * Demo/sample user IDs always use the illustrative secret so Edge middleware can
 * verify without reading AUTH_SESSION_SECRET from the environment.
 */
export function resolveSessionSecretForSigning(subjectUserId?: string): string {
  if (subjectUserId === SAMPLE_AUTH_USER_ID || shouldUseSampleWorkspaceAuth()) {
    return SAMPLE_WORKSPACE_SESSION_SECRET
  }
  const configured = process.env.AUTH_SESSION_SECRET?.trim()
  if (configured) return configured
  if (process.env.NODE_ENV === 'production') {
    throw new Error('AUTH_SESSION_SECRET is required in production')
  }
  return DEV_FALLBACK_SECRET
}

/**
 * Secrets to try when verifying (Edge middleware + API).
 * Sample secret is always tried so middleware matches Node sample sign-in even when
 * .env.local sets NODE_ENV=production or Edge omits AMS_SAMPLE_WORKSPACE.
 */
export function resolveSessionSecretsForVerification(): string[] {
  const configured = process.env.AUTH_SESSION_SECRET?.trim()
  const secrets = [SAMPLE_WORKSPACE_SESSION_SECRET]
  if (configured) secrets.push(configured)
  secrets.push(DEV_FALLBACK_SECRET)
  return [...new Set(secrets)]
}

function toArrayBuffer(view: Uint8Array): ArrayBuffer {
  const copy = new Uint8Array(view.byteLength)
  copy.set(view)
  return copy.buffer
}

async function hmacKey(secret: string): Promise<CryptoKey> {
  const raw = toArrayBuffer(new TextEncoder().encode(secret))
  return crypto.subtle.importKey('raw', raw, { name: 'HMAC', hash: 'SHA-256' }, false, [
    'sign',
    'verify',
  ])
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

async function verifyWithSecret(
  token: string,
  secret: string,
): Promise<SessionData | null> {
  const dot = token.indexOf('.')
  if (dot <= 0) return null
  const json = token.slice(0, dot)
  const sig = token.slice(dot + 1)
  try {
    const key = await hmacKey(secret)
    const valid = await crypto.subtle.verify(
      'HMAC',
      key,
      toArrayBuffer(b64urlDecode(sig)),
      toArrayBuffer(new TextEncoder().encode(json)),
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

export async function createSessionToken(data: Omit<SessionData, 'exp'>): Promise<string> {
  const secret = resolveSessionSecretForSigning(data.sub)
  const payload: SessionData = { ...data, exp: Math.floor(Date.now() / 1000) + MAX_AGE_SECONDS }
  const json = b64urlEncode(new TextEncoder().encode(JSON.stringify(payload)))
  const key = await hmacKey(secret)
  const sig = await crypto.subtle.sign('HMAC', key, toArrayBuffer(new TextEncoder().encode(json)))
  return `${json}.${b64urlEncode(new Uint8Array(sig))}`
}

export async function verifySessionToken(token: string | undefined | null): Promise<SessionData | null> {
  if (!token) return null
  for (const secret of resolveSessionSecretsForVerification()) {
    const session = await verifyWithSecret(token, secret)
    if (session) return session
  }
  return null
}

export const SESSION_COOKIE = COOKIE
export const SESSION_MAX_AGE = MAX_AGE_SECONDS
