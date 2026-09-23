import { describe, it, expect } from 'vitest';
import { parseAgentDocYaml, parseAgentDocAuto } from '@/lib/agent-doc';

// ---------------------------------------------------------------------------
// parseAgentDocYaml — happy path
// ---------------------------------------------------------------------------

const VALID_YAML = `
project: insurance-claims
team: data-platform
agents:
  - name: Triage Agent
    systemPrompt: "You are a triage agent that classifies inbound tickets."
  - name: Reply Drafter
    systemPrompt: "You draft replies based on the triage result."
    receivesFrom:
      - Triage Agent
`;

describe('parseAgentDocYaml', () => {
  it('parses a valid YAML document', () => {
    const result = parseAgentDocYaml(VALID_YAML);
    expect(result.ok).toBe(true);
    if (!result.ok) throw new Error('expected ok');
    expect(result.doc.project).toBe('insurance-claims');
    expect(result.doc.agents).toHaveLength(2);
    expect(result.doc.agents[0].name).toBe('Triage Agent');
    expect(result.doc.agents[1].name).toBe('Reply Drafter');
    expect(result.doc.agents[1].receivesFrom).toContain('Triage Agent');
  });

  it('returns an error for invalid YAML syntax', () => {
    const result = parseAgentDocYaml('project: [unclosed bracket\nagents:\n  - name: A');
    expect(result.ok).toBe(false);
    if (result.ok) throw new Error('expected error');
    expect(result.errors[0]).toMatch(/Not valid YAML/i);
  });

  it('returns field-level errors for missing required fields', () => {
    const result = parseAgentDocYaml('agents:\n  - name: A');
    expect(result.ok).toBe(false);
    if (result.ok) throw new Error('expected error');
    expect(result.errors.some(e => /project/i.test(e))).toBe(true);
  });
});

// ---------------------------------------------------------------------------
// parseAgentDocAuto — JSON-then-YAML fallback
// ---------------------------------------------------------------------------

const VALID_JSON = JSON.stringify({
  project: 'support-copilot',
  agents: [{ name: 'KB Researcher', systemPrompt: 'You search the knowledge base.' }],
});

describe('parseAgentDocAuto', () => {
  it('parses valid JSON when input starts with {', () => {
    const result = parseAgentDocAuto(VALID_JSON);
    expect(result.ok).toBe(true);
    if (!result.ok) throw new Error('expected ok');
    expect(result.doc.project).toBe('support-copilot');
  });

  it('falls back to YAML when input is clearly not JSON', () => {
    const result = parseAgentDocAuto(VALID_YAML);
    expect(result.ok).toBe(true);
    if (!result.ok) throw new Error('expected ok');
    expect(result.doc.project).toBe('insurance-claims');
  });

  it('returns JSON errors when input looks like JSON but is invalid', () => {
    const result = parseAgentDocAuto('{ "project": "x", broken }');
    expect(result.ok).toBe(false);
  });
});
