import { describe, expect, it } from 'vitest';
import {
  AGENT_DOC_LIMITS,
  SAMPLE_AGENT_DOC,
  parseAgentDoc,
  parseAgentDocJson,
  toSubAgentSpecs,
  topoLevels,
  usesGeneratedPrompt,
} from '@/lib/agent-doc';
import { generateSystemPrompt, generateVerbosePrompt, generateLeanPrompt, isLeanRole } from '@/lib/prompt-gen';

describe('parseAgentDoc', () => {
  it('accepts a minimal doc (project + one agent name) and fills defaults', () => {
    const res = parseAgentDoc({ project: 'my-bot', agents: [{ name: 'Solo Agent' }] });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.doc.project).toBe('my-bot');
    expect(res.doc.environment).toBe('demo');
    expect(res.doc.team).toBe('platform');
    expect(res.doc.agents).toHaveLength(1);
    expect(res.doc.agents[0].id).toBe('solo-agent');
    expect(res.doc.generatedSampleRequest).toBe(true);
    expect(res.doc.sampleRequest.length).toBeGreaterThan(20);
  });

  it('accepts the shipped sample document', () => {
    const res = parseAgentDoc(SAMPLE_AGENT_DOC);
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.doc.agents).toHaveLength(3);
    // Reply Drafter fan-in from both upstream agents
    expect(res.doc.agents[2].dependsOn).toEqual(['ticket-triage', 'kb-researcher']);
  });

  it('rejects a missing project', () => {
    const res = parseAgentDoc({ agents: [{ name: 'A' }] });
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.errors.join(' ')).toMatch(/project/);
  });

  it('rejects unknown top-level and agent-level fields (no technical fields allowed)', () => {
    const res = parseAgentDoc({
      project: 'p',
      expectedTier: 'tier-low',
      agents: [{ name: 'A', tool: 'db' }],
    });
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.errors.some((e) => e.includes('"expectedTier"'))).toBe(true);
    expect(res.errors.some((e) => e.includes('"tool"'))).toBe(true);
  });

  it('rejects an unknown receivesFrom reference', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [{ name: 'A' }, { name: 'B', receivesFrom: ['Ghost'] }],
    });
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.errors.join(' ')).toMatch(/Ghost/);
  });

  it('rejects cyclic hand-offs', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [
        { name: 'A', receivesFrom: ['B'] },
        { name: 'B', receivesFrom: ['A'] },
      ],
    });
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.errors.join(' ')).toMatch(/loop|cycle/i);
  });

  it('rejects more than the max number of agents', () => {
    const agents = Array.from({ length: AGENT_DOC_LIMITS.maxAgents + 1 }, (_, i) => ({ name: `Agent ${i}` }));
    const res = parseAgentDoc({ project: 'p', agents });
    expect(res.ok).toBe(false);
  });

  it('defaults to a sequential chain when no receivesFrom is given anywhere', () => {
    const res = parseAgentDoc({ project: 'p', agents: [{ name: 'One' }, { name: 'Two' }, { name: 'Three' }] });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(res.doc.agents[0].dependsOn).toEqual([]);
    expect(res.doc.agents[1].dependsOn).toEqual(['one']);
    expect(res.doc.agents[2].dependsOn).toEqual(['two']);
  });
});

describe('parseAgentDocJson', () => {
  it('reports invalid JSON with a friendly message', () => {
    const res = parseAgentDocJson('{ not json');
    expect(res.ok).toBe(false);
    if (res.ok) return;
    expect(res.errors[0]).toMatch(/Not valid JSON/);
  });

  it('rejects oversized documents', () => {
    const res = parseAgentDocJson('x'.repeat(AGENT_DOC_LIMITS.maxDocChars + 1));
    expect(res.ok).toBe(false);
  });
});

describe('topoLevels', () => {
  it('computes parallel levels for a fan-in DAG', () => {
    const res = parseAgentDoc(SAMPLE_AGENT_DOC);
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const levels = topoLevels(res.doc.agents);
    expect(levels).not.toBeNull();
    expect(levels!.map((l) => l.map((a) => a.id))).toEqual([
      ['ticket-triage'],
      ['kb-researcher'],
      ['reply-drafter'],
    ]);
  });

  it('puts independent agents in the same level', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [
        { name: 'A', receivesFrom: [] },
        { name: 'B', receivesFrom: [] },
        { name: 'C', receivesFrom: ['A', 'B'] },
      ],
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const levels = topoLevels(res.doc.agents)!;
    expect(levels[0].map((a) => a.id).sort()).toEqual(['a', 'b']);
    expect(levels[1].map((a) => a.id)).toEqual(['c']);
  });

  it('returns null on a cycle', () => {
    expect(
      topoLevels([
        { id: 'a', dependsOn: ['b'] },
        { id: 'b', dependsOn: ['a'] },
      ]),
    ).toBeNull();
  });
});

describe('toSubAgentSpecs (normalizer)', () => {
  it('fills internal fields and hard-disables the semantic cache', () => {
    const res = parseAgentDoc(SAMPLE_AGENT_DOC);
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const specs = toSubAgentSpecs(res.doc);
    expect(specs).toHaveLength(3);
    for (const spec of specs) {
      expect(spec.noCache).toBe(true);
      expect(spec.expectedTier).toBe('tier-mid');
      expect(spec.systemPrompt.length).toBeGreaterThan(0);
    }
    // description-based tool inference is cosmetic but deterministic
    expect(specs[0].tool).toBe('classifier');
    expect(specs[1].tool).toBe('retrieval');
  });

  it('uses the user prompt verbatim when provided, generates otherwise', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [
        { name: 'With Prompt', systemPrompt: 'You are terse. Answer in one line.' },
        { name: 'Without Prompt', description: 'summarizes things' },
      ],
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(usesGeneratedPrompt(res.doc.agents[0])).toBe(false);
    expect(usesGeneratedPrompt(res.doc.agents[1])).toBe(true);
    const specs = toSubAgentSpecs(res.doc);
    expect(specs[0].systemPrompt).toBe('You are terse. Answer in one line.');
    expect(specs[1].systemPrompt.length).toBeGreaterThan(1000); // verbose baseline
  });
});

describe('generateVerbosePrompt', () => {
  it('is deterministic and verbose (>300 estimated tokens) with a clear output instruction', () => {
    const res = parseAgentDoc({ project: 'p', agents: [{ name: 'Agent X', description: 'checks invoices' }] });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const p1 = generateVerbosePrompt(res.doc.agents[0], res.doc);
    const p2 = generateVerbosePrompt(res.doc.agents[0], res.doc);
    expect(p1).toBe(p2);
    // ~4 chars/token heuristic used by the playground → >300 tokens needs >1200 chars
    expect(p1.length).toBeGreaterThan(1200);
    expect(p1).toContain('OUTPUT INSTRUCTION');
    expect(p1).toContain('checks invoices');
  });
});

describe('role-aware prompt sizing', () => {
  it('classifies mechanical roles as lean and reasoning roles as verbose', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [
        { name: 'Application Intake', description: 'Extracts and normalizes the application into a structured summary.' },
        { name: 'Underwriting Recommendation', description: 'Weighs the credit and fraud signals to decide approve or decline.' },
      ],
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    expect(isLeanRole(res.doc.agents[0])).toBe(true);
    expect(isLeanRole(res.doc.agents[1])).toBe(false);
  });

  it('generateLeanPrompt is deterministic, under the 500-token threshold, and keeps an output instruction', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [{ name: 'Intake', description: 'extracts fields from the request' }],
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const p1 = generateLeanPrompt(res.doc.agents[0], res.doc);
    const p2 = generateLeanPrompt(res.doc.agents[0], res.doc);
    expect(p1).toBe(p2);
    // 500-token threshold ≈ 2000 chars at 4 chars/token; lean must stay well under.
    expect(p1.length).toBeLessThan(2000);
    expect(p1).toContain('OUTPUT INSTRUCTION');
    expect(p1).toContain('extracts fields from the request');
  });

  it('generateSystemPrompt dispatches lean vs verbose so some agents fall under the threshold', () => {
    const res = parseAgentDoc({
      project: 'p',
      agents: [
        { name: 'Extractor', description: 'extracts and formats the raw input' },
        { name: 'Risk Analyst', description: 'analyzes the extracted data and assesses overall risk' },
      ],
    });
    expect(res.ok).toBe(true);
    if (!res.ok) return;
    const lean = generateSystemPrompt(res.doc.agents[0], res.doc);
    const verbose = generateSystemPrompt(res.doc.agents[1], res.doc);
    expect(lean.length).toBeLessThan(2000);
    expect(verbose.length).toBeGreaterThan(2000);
  });
});
