import { describe, expect, it, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { AgentDetailDrawer } from '@/components/workflow/AgentDetailDrawer';
import { parseAgentDoc, toSubAgentSpecs, SAMPLE_AGENT_DOC } from '@/lib/agent-doc';
import type { SubAgentResult, SubAgentSpec } from '@/lib/workflow';

function specs(): SubAgentSpec[] {
  const res = parseAgentDoc(SAMPLE_AGENT_DOC);
  if (!res.ok) throw new Error('sample doc must parse');
  return toSubAgentSpecs(res.doc);
}

function resultFor(spec: SubAgentSpec, overrides: Partial<SubAgentResult> = {}): SubAgentResult {
  return {
    id: spec.id,
    label: spec.label,
    role: spec.role,
    dependsOn: spec.dependsOn,
    tier: 'tier-high',
    model: 'demo-model',
    inputTokens: 100,
    outputTokens: 50,
    thinkingTokens: 0,
    costUsd: 0.01,
    latencyMs: 1200,
    cacheState: 'miss',
    routedFrom: 'tier-high',
    routedTo: 'tier-high',
    promptTokensBefore: 100,
    promptTokensAfter: 100,
    compressionSource: null,
    systemPromptOriginal: 'ORIGINAL PROMPT for ' + spec.label,
    systemPromptSent: 'ORIGINAL PROMPT for ' + spec.label,
    userMessage: `INPUT for ${spec.label}`,
    output: `OUTPUT from ${spec.label}`,
    source: 'demo',
    ...overrides,
  };
}

describe('AgentDetailDrawer', () => {
  it('renders nothing when no spec is selected', () => {
    const { container } = render(
      <AgentDetailDrawer spec={null} onClose={vi.fn()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it('shows the selected agent input, output and prompt', () => {
    const s = specs();
    const spec = s[0];
    render(
      <AgentDetailDrawer spec={spec} unoptResult={resultFor(spec)} onClose={vi.fn()} />,
    );
    expect(screen.getByText(spec.label)).toBeInTheDocument();
    expect(screen.getByText('Input')).toBeInTheDocument();
    expect(screen.getByText('Output')).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`INPUT for ${spec.label}`))).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`OUTPUT from ${spec.label}`))).toBeInTheDocument();
  });

  it('shows a run toggle and a prompt compression diff on the optimized run', () => {
    const s = specs();
    const spec = s[0];
    const unopt = resultFor(spec);
    const opt = resultFor(spec, {
      routedFrom: 'tier-high',
      routedTo: 'tier-low',
      systemPromptSent: 'SHORT PROMPT',
      promptTokensBefore: 100,
      promptTokensAfter: 40,
      compressionSource: 'local',
      output: `OPT OUTPUT from ${spec.label}`,
    });

    render(
      <AgentDetailDrawer spec={spec} unoptResult={unopt} optResult={opt} onClose={vi.fn()} />,
    );

    // defaults to optimized view when available
    expect(screen.getByText(new RegExp(`OPT OUTPUT from ${spec.label}`))).toBeInTheDocument();
    // compression diff surfaces the reduction and both prompt versions
    expect(screen.getByText(/Compressed system prompt/i)).toBeInTheDocument();
    expect(screen.getByText(/Original system prompt/i)).toBeInTheDocument();
    expect(screen.getByText('SHORT PROMPT')).toBeInTheDocument();

    // toggling back to unoptimized shows the original output
    fireEvent.click(screen.getByRole('button', { name: /^Unoptimized$/ }));
    expect(screen.getByText(new RegExp(`OUTPUT from ${spec.label}$`))).toBeInTheDocument();
  });
});
