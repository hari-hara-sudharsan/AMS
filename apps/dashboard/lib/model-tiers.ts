/**
 * Model → tier configuration (single source of truth for the dashboard).
 *
 * The overview "Model Tier Mix" donut buckets every model into frontier / mid /
 * oss. Previously this was a hardcoded regex inside format.ts. This module makes
 * it CONFIG-DRIVEN so new models can be classified without a code change:
 *
 *   1. Explicit overrides (DEFAULT_MODEL_TIERS below, or the
 *      NEXT_PUBLIC_MODEL_TIERS env var) — exact match wins first, then longest
 *      substring match. This mirrors the gateway's tier-high / tier-mid / tier-low
 *      model groups in proxy_config.yaml so the dashboard agrees with
 *      how the gateway actually routes.
 *   2. Heuristic fallback (keyword regex) for anything not in the config, so an
 *      unseen model still lands in a sensible bucket instead of crashing.
 *
 * To override per-deployment, set NEXT_PUBLIC_MODEL_TIERS to a JSON object, e.g.
 *   NEXT_PUBLIC_MODEL_TIERS='{"azure/gpt-5.6-terra":"mid","my-ft-model":"oss"}'
 */

export type ModelTier = 'frontier' | 'mid' | 'oss'

// Explicit model→tier map. Keys are matched case-insensitively, first by exact
// equality, then by longest substring contained in the model name. Keep these
// aligned with services/gateway/proxy_config*.yaml model groups.
export const DEFAULT_MODEL_TIERS: Record<string, ModelTier> = {
  // ── Azure AI Foundry (the only deployed provider; one model per gateway tier) ──
  'gpt-5.6-sol': 'frontier',
  'gpt-5.6-terra': 'mid',
  'gpt-5.6-luna': 'mid',
  // ── Open-source / self-hosted ──
  'llama': 'oss',
  'mixtral': 'oss',
  'mistral-7b': 'oss',
  'qwen': 'oss',
  'gemma': 'oss',
  'phi': 'oss',
  'deepseek': 'oss',
}

let _cachedConfig: Record<string, ModelTier> | null = null

function loadConfig(): Record<string, ModelTier> {
  if (_cachedConfig) return _cachedConfig
  const merged: Record<string, ModelTier> = {}
  for (const [k, v] of Object.entries(DEFAULT_MODEL_TIERS)) merged[k.toLowerCase()] = v
  const raw = process.env.NEXT_PUBLIC_MODEL_TIERS
  if (raw) {
    try {
      const parsed = JSON.parse(raw) as Record<string, string>
      for (const [k, v] of Object.entries(parsed)) {
        if (v === 'frontier' || v === 'mid' || v === 'oss') merged[k.toLowerCase()] = v
      }
    } catch {
      // Invalid JSON in the env override is ignored; defaults still apply.
    }
  }
  _cachedConfig = merged
  return merged
}

// Heuristic fallback for models not present in the config map.
function heuristicTier(modelLower: string): ModelTier {
  if (/\b(ollama|llama|mistral-7b|mixtral|phi|gemma|qwen|deepseek)\b/.test(modelLower)) return 'oss'
  if (/\b(flash|mini|lite|nano|haiku|small)\b/.test(modelLower) || modelLower.includes('gpt-3.5')) return 'mid'
  return 'frontier'
}

/**
 * Classify a model name into a tier using the config first, then the heuristic.
 * Exact (case-insensitive) match wins; otherwise the longest configured key that
 * is a substring of the model name wins; otherwise the keyword heuristic decides.
 */
export function tierForModel(modelName: string): ModelTier {
  const m = (modelName ?? '').toLowerCase()
  if (!m) return 'frontier'
  const config = loadConfig()
  if (config[m]) return config[m]
  let bestKey = ''
  for (const key of Object.keys(config)) {
    if (m.includes(key) && key.length > bestKey.length) bestKey = key
  }
  if (bestKey) return config[bestKey]
  return heuristicTier(m)
}
