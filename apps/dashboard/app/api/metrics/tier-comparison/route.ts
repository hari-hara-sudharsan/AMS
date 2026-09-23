import { NextRequest, NextResponse } from 'next/server';

interface TierMetrics {
  tier: 'tier-high' | 'tier-mid' | 'tier-low';
  callCount: number;
  avgCostUsd: number;
  totalCostUsd: number;
  avgLatencyMs: number;
  p95LatencyMs: number;
  avgTokens: number;
  avgInputTokens: number;
  avgOutputTokens: number;
}

interface TierComparisonResponse {
  tiers: TierMetrics[];
  timeWindow: {
    from: string;
    to: string;
  };
  totalCalls: number;
}

export async function GET(request: NextRequest): Promise<NextResponse<TierComparisonResponse | { error: string }>> {
  const searchParams = request.nextUrl.searchParams;
  const project = searchParams.get('project') || 'default';
  const from = searchParams.get('from') || new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString();
  const to = searchParams.get('to') || new Date().toISOString();

  // This data is optional context for the playground, sourced from Langfuse via
  // the economics service which can be slow or offline. It must never block or
  // error the page — on any failure we return an empty (200) result so the
  // dashboard renders its formula-based estimates instead.
  const emptyResult: TierComparisonResponse = {
    tiers: (['tier-high', 'tier-mid', 'tier-low'] as const).map((tier) => ({
      tier,
      callCount: 0,
      avgCostUsd: 0,
      totalCostUsd: 0,
      avgLatencyMs: 0,
      p95LatencyMs: 0,
      avgTokens: 0,
      avgInputTokens: 0,
      avgOutputTokens: 0,
    })),
    timeWindow: { from, to },
    totalCalls: 0,
  };

  const economicsBase = process.env.ECONOMICS_SERVICE_URL || 'http://localhost:8001';
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 15_000);

  try {
    // Query economics service for model distribution, grouped by routed model.
    const metricsUrl = new URL(`${economicsBase}/metrics/model-distribution`);
    metricsUrl.search = new URLSearchParams({ project, from, to }).toString();

    const metricsResponse = await fetch(metricsUrl.toString(), {
      headers: {
        'Content-Type': 'application/json',
        ...(process.env.AEP_API_KEY ? { 'X-AEP-API-Key': process.env.AEP_API_KEY } : {}),
      },
      cache: 'no-store',
      signal: controller.signal,
    });

    if (!metricsResponse.ok) {
      return NextResponse.json(emptyResult);
    }

    const data = await metricsResponse.json();

    // Transform model distribution into tier comparison
    const tierMap = new Map<string, TierMetrics>();

    if (data.distribution && Array.isArray(data.distribution)) {
      for (const item of data.distribution) {
        const modelName = item.model_name || '';

        // Map model names to tiers
        let tier: 'tier-high' | 'tier-mid' | 'tier-low' | null = null;
        if (modelName.includes('pro')) tier = 'tier-high';
        else if (modelName.includes('flash') && !modelName.includes('lite')) tier = 'tier-mid';
        else if (modelName.includes('lite')) tier = 'tier-low';
        else if (modelName.includes('tier-high') || modelName === 'tier-high') tier = 'tier-high';
        else if (modelName.includes('tier-mid') || modelName === 'tier-mid') tier = 'tier-mid';
        else if (modelName.includes('tier-low') || modelName === 'tier-low') tier = 'tier-low';

        if (!tier) continue;

        const existing = tierMap.get(tier) || {
          tier,
          callCount: 0,
          avgCostUsd: 0,
          totalCostUsd: 0,
          avgLatencyMs: 0,
          p95LatencyMs: 0,
          avgTokens: 0,
          avgInputTokens: 0,
          avgOutputTokens: 0,
        };

        existing.callCount += item.call_count || 1;
        existing.totalCostUsd += item.total_cost || 0;
        existing.avgTokens = (existing.avgTokens + (item.avg_tokens || 0)) / 2;
        existing.avgInputTokens = (existing.avgInputTokens + (item.avg_input_tokens || 0)) / 2;
        existing.avgOutputTokens = (existing.avgOutputTokens + (item.avg_output_tokens || 0)) / 2;

        tierMap.set(tier, existing);
      }
    }

    // Calculate averages and ensure all tiers are present
    const tiers: TierMetrics[] = [];
    for (const tier of ['tier-high', 'tier-mid', 'tier-low'] as const) {
      const metrics = tierMap.get(tier);
      if (metrics) {
        metrics.avgCostUsd = metrics.totalCostUsd / Math.max(1, metrics.callCount);
        tiers.push(metrics);
      } else {
        // Tier with no data - use zero metrics
        tiers.push({
          tier,
          callCount: 0,
          avgCostUsd: 0,
          totalCostUsd: 0,
          avgLatencyMs: 0,
          p95LatencyMs: 0,
          avgTokens: 0,
          avgInputTokens: 0,
          avgOutputTokens: 0,
        });
      }
    }

    const totalCalls = tiers.reduce((sum, t) => sum + t.callCount, 0);

    return NextResponse.json({
      tiers,
      timeWindow: { from, to },
      totalCalls,
    });
  } catch (error) {
    // Timeout / network / parse error → degrade gracefully, never 500.
    console.warn('tier-comparison: returning empty result —', error instanceof Error ? error.message : error);
    return NextResponse.json(emptyResult);
  } finally {
    clearTimeout(timer);
  }
}
