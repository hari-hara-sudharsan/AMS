import { NextRequest, NextResponse } from 'next/server';
import {
  TIER_MODEL,
  TIER_PRICING,
  buildDemoCompletion,
  gatewayConfig,
  isTierKey,
  parseUsage,
  type TierKey,
} from '@/lib/gateway';
import { isSimulationMode } from '@/lib/simulation/env';

interface GenerateRequest {
  prompt: string;
  tier: TierKey;
  /** When true, skip the gateway entirely and return a fast simulated result. */
  demo?: boolean;
}

interface GenerateResponse {
  response: string;
  inputTokens: number;
  outputTokens: number;
  thinkingTokens: number;
  costUsd: number;
  /** 'live' = real model output, 'demo' = offline simulated output. */
  source: 'live' | 'demo';
  /** True when the gateway served this from its semantic cache (no model spend). */
  cached?: boolean;
}

// Hard cap so a stalled upstream never freezes the playground. Real completions
// (even on tier-high) comfortably finish inside this window.
const GENERATE_TIMEOUT_MS = 30_000;

export async function POST(
  request: NextRequest,
): Promise<NextResponse<GenerateResponse | { error: string }>> {
  let body: GenerateRequest;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 });
  }

  const { prompt, tier, demo } = body;

  if (!prompt || !tier) {
    return NextResponse.json({ error: 'Missing prompt or tier' }, { status: 400 });
  }
  if (!isTierKey(tier)) {
    return NextResponse.json({ error: `Invalid tier: ${tier}` }, { status: 400 });
  }

  // Caller already knows the gateway is down (classify fell back to heuristic),
  // so return an instant simulated result instead of waiting on a dead upstream.
  if (demo || isSimulationMode()) {
    return NextResponse.json(buildDemoCompletion(prompt, tier));
  }

  const { url, masterKey } = gatewayConfig();
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), GENERATE_TIMEOUT_MS);

  try {
    const gatewayResponse = await fetch(`${url}/v1/chat/completions`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${masterKey}`,
      },
      body: JSON.stringify({
        model: TIER_MODEL[tier],
        messages: [{ role: 'user', content: prompt }],
        temperature: 0.7,
        max_tokens: 4000,
        metadata: {
          source: 'playground',
          route_mode: 'pinned', // Use exact tier, no routing override
          // Tagged so this real (billed) spend is visible under the shared
          // "default" bucket in cost/optimization views instead of being
          // fully untagged.
          tags: [
            'ae.project:default',
            'ae.environment:demo',
            'ae.team:platform',
            'ae.feature:playground',
            'ae.usecase:tier-compare',
            'ae.agent_name:playground-generate',
          ],
        },
      }),
      signal: controller.signal,
    });

    if (!gatewayResponse.ok) {
      throw new Error(`gateway ${gatewayResponse.status}`);
    }

    const data = await gatewayResponse.json();
    const responseText = data.choices?.[0]?.message?.content || '';
    const usage = parseUsage(data, TIER_PRICING[tier]);
    const cached = Boolean(gatewayResponse.headers.get('x-litellm-cache-key')) || data._hidden_params?.cache_hit === true;

    return NextResponse.json({
      response: responseText,
      inputTokens: usage.inputTokens,
      outputTokens: usage.outputTokens,
      thinkingTokens: usage.thinkingTokens,
      costUsd: usage.costUsd,
      source: 'live',
      cached,
    });
  } catch (error) {
    // Gateway timed out or errored → return a graceful simulated result so the
    // playground always renders a usable comparison instead of an error card.
    console.warn(
      `generate(${tier}): falling back to demo —`,
      error instanceof Error ? error.message : error,
    );
    return NextResponse.json(buildDemoCompletion(prompt, tier));
  } finally {
    clearTimeout(timer);
  }
}
