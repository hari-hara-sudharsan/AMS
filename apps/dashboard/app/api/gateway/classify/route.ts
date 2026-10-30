import { type NextRequest } from 'next/server'
import { isSimulationMode } from '@/lib/simulation/env'

const CLASSIFIER_MODEL = 'tier-low'
const CLASSIFIER_PROMPT_MAX_CHARS = 600
// Canary timeout: classify is the fast probe that tells the playground whether the
// live gateway is responsive. If it can't answer quickly we fall back to a local
// heuristic so the UI never hangs waiting on an unreachable upstream.
const CLASSIFY_TIMEOUT_MS = 20_000

const SYSTEM_PROMPT = `You are a prompt complexity classifier. Rate the user's prompt complexity from 0.0 to 1.0.
- 0.0–0.32: trivial (classify, label, lookup, simple extract)
- 0.33–0.65: moderate (summarise, compare, short explain, structured output)
- 0.66–1.0: complex (multi-step reasoning, synthesis, code generation, design, proof)
Respond with valid JSON only, no markdown: {"complexity": <float between 0.0 and 1.0>}`

const TIER_BY_SCORE = [
  { threshold: 0.66, tier: 'tier-high' },
  { threshold: 0.33, tier: 'tier-mid' },
  { threshold: 0.0,  tier: 'tier-low'  },
]

function tierForScore(score: number): string {
  for (const entry of TIER_BY_SCORE) {
    if (score >= entry.threshold) return entry.tier
  }
  return 'tier-low'
}

function confidenceForScore(complexity: number): number {
  if (complexity >= 0.66) return Math.min(1, 0.7 + (complexity - 0.66) * 0.88)
  if (complexity >= 0.33) return Math.min(1, 0.55 + Math.abs(complexity - 0.495) * 0.9)
  return Math.min(1, 0.7 + (0.33 - complexity) * 0.88)
}

const COMPLEX_SIGNALS = [
  'plan', 'design', 'architect', 'prove', 'optimi', 'synthesi', 'code', 'implement',
  'debug', 'analyz', 'compare', 'tradeoff', 'strategy', 'multi-step', 'reason',
  'explain why', 'derive', 'evaluate', 'refactor', 'forecast',
]
const TRIVIAL_SIGNALS = [
  'classify', 'label', 'lookup', 'list', 'define', 'translate', 'what is',
  'yes or no', 'extract', 'format', 'count', 'spell', 'capital of',
]

/**
 * Fast, deterministic, network-free complexity estimate used when the live
 * classifier is unreachable. Combines prompt length, intent keywords and clause
 * density so the routing decision still feels meaningful in offline demo mode.
 */
function heuristicComplexity(text: string): number {
  const t = text.toLowerCase()
  const wordCount = t.split(/\s+/).filter(Boolean).length
  let score = Math.min(0.6, wordCount / 100)
  for (const s of COMPLEX_SIGNALS) if (t.includes(s)) score += 0.14
  for (const s of TRIVIAL_SIGNALS) if (t.includes(s)) score -= 0.14
  const clauses = (t.match(/[.,;?]/g) || []).length
  score += Math.min(0.2, clauses * 0.02)
  return Math.max(0.05, Math.min(0.98, score))
}

function heuristicResponse(text: string) {
  const complexity = heuristicComplexity(text)
  return Response.json({
    complexity,
    tier: tierForScore(complexity),
    // Heuristic is inherently less certain than a model classification.
    confidence: Math.min(0.72, confidenceForScore(complexity)),
    source: 'heuristic',
  })
}

export async function POST(request: NextRequest) {
  let text = ''
  try {
    const body = await request.json()
    text = (body.text as string)?.trim() ?? ''
  } catch {
    return Response.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  if (!text) return Response.json({ error: 'text required' }, { status: 400 })
  if (isSimulationMode()) return heuristicResponse(text)

  const gatewayUrl = process.env.LITELLM_URL || 'http://localhost:4000'
  const masterKey = process.env.LITELLM_MASTER_KEY || 'test-key'
  const truncated = text.slice(0, CLASSIFIER_PROMPT_MAX_CHARS)

  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), CLASSIFY_TIMEOUT_MS)
  try {
    const resp = await fetch(`${gatewayUrl}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${masterKey}`,
      },
      body: JSON.stringify({
        model: CLASSIFIER_MODEL,
        messages: [
          { role: 'system', content: SYSTEM_PROMPT },
          { role: 'user', content: truncated },
        ],
        // no temperature -- the tier-low Azure deployment (gpt-5.6-luna) is a
        // reasoning-style model that rejects any non-default temperature.
        max_tokens: 2000,
        metadata: {
          source: 'playground-classify',
          tags: [
            'ae.project:default',
            'ae.environment:internal',
            'ae.team:aep-platform',
            'ae.feature:playground',
            'ae.usecase:complexity-classify',
            'ae.agent_name:playground-classifier',
          ],
        },
      }),
      signal: controller.signal,
    })

    if (!resp.ok) throw new Error(`gateway ${resp.status}`)

    const payload = await resp.json()
    const content: string = payload.choices?.[0]?.message?.content?.trim() ?? ''

    // Strip markdown code fences if present
    const jsonStr = content.replace(/^```(?:json)?\s*/i, '').replace(/\s*```$/, '').trim()
    const parsed = JSON.parse(jsonStr)
    const complexity = Math.max(0, Math.min(1, Number(parsed.complexity ?? 0.5)))

    return Response.json({
      complexity,
      tier: tierForScore(complexity),
      confidence: confidenceForScore(complexity),
      source: 'gateway',
    })
  } catch (err) {
    // Gateway down, slow, or returned junk → fall back to the local heuristic so
    // the playground stays responsive instead of surfacing a 5xx error.
    console.warn('classify: falling back to heuristic —', err instanceof Error ? err.message : err)
    return heuristicResponse(text)
  } finally {
    clearTimeout(timer)
  }
}
