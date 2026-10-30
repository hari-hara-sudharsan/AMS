import { NextRequest, NextResponse } from 'next/server';
import { runOneAgent, type OptimizeFlags } from '@/lib/agent-exec';
import {
  WORKFLOW,
  type RunAggregate,
  type SubAgentResult,
  type WorkflowMode,
  type WorkflowResponse,
} from '@/lib/workflow';
import { gatewayConfig } from '@/lib/gateway';
import { isSimulationMode } from '@/lib/simulation/env';

export const maxDuration = 300;

interface WorkflowRequest {
  prompt: string;
  optimize: OptimizeFlags;
  demo?: boolean;
}

function aggregate(mode: WorkflowMode, subagents: SubAgentResult[]): RunAggregate {
  return {
    mode,
    subagents,
    totalCostUsd: subagents.reduce((s, a) => s + a.costUsd, 0),
    totalInputTokens: subagents.reduce((s, a) => s + a.inputTokens, 0),
    totalOutputTokens: subagents.reduce((s, a) => s + a.outputTokens, 0),
    totalThinkingTokens: subagents.reduce((s, a) => s + a.thinkingTokens, 0),
    totalLatencyMs: subagents.reduce((s, a) => s + a.latencyMs, 0),
    cacheHits: subagents.filter((a) => a.cacheState === 'hit').length,
    downgradedCount: subagents.filter((a) => a.routedTo !== 'tier-high').length,
  };
}

async function runChain(
  prompt: string,
  mode: WorkflowMode,
  optimize: OptimizeFlags,
  demo: boolean,
): Promise<RunAggregate> {
  const priorOutputs: Record<string, string> = {};
  const subagents: SubAgentResult[] = [];

  for (const spec of WORKFLOW) {
    const result = await runOneAgent(spec, prompt, priorOutputs, mode, optimize, demo);
    priorOutputs[spec.id] = result.output;
    subagents.push(result);
  }

  return aggregate(mode, subagents);
}

export async function POST(
  request: NextRequest,
): Promise<NextResponse<WorkflowResponse | { error: string }>> {
  let body: WorkflowRequest;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 });
  }

  const prompt = (body.prompt || '').trim();
  if (!prompt) {
    return NextResponse.json({ error: 'prompt required' }, { status: 400 });
  }

  const optimize: OptimizeFlags = {
    routing: Boolean(body.optimize?.routing),
    cache: Boolean(body.optimize?.cache),
    compression: Boolean(body.optimize?.compression),
  };
  // Simulation mode never waits on the gateway — every agent uses the offline path.
  const demo = Boolean(body.demo) || isSimulationMode();

  // When cache is enabled for the optimized run, register the demo feature with
  // the gateway before running — this simulates the "enable_cache action item
  // applied" state so the hook allows semantic caching for coverage agent calls.
  if (optimize.cache && !demo) {
    const { url, masterKey } = gatewayConfig();
    fetch(`${url}/internal/cache/update`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${masterKey}` },
      body: JSON.stringify({
        project: 'claims-processing',
        feature: 'claims-workflow',
        enabled: true,
        similarity_threshold: 0.92,
        ttl: 3600,
      }),
    }).catch(() => {});
  }

  const [baseline, optimized] = await Promise.all([
    runChain(prompt, 'baseline', optimize, demo),
    runChain(prompt, 'optimized', optimize, demo),
  ]);

  const degraded =
    demo ||
    baseline.subagents.some((a) => a.source === 'demo') ||
    optimized.subagents.some((a) => a.source === 'demo');

  return NextResponse.json({ baseline, optimized, degraded });
}
