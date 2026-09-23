import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { AgentUploadModal } from '@/components/workflow/AgentUploadModal';
import { WorkflowCanvas } from '@/components/workflow/WorkflowCanvas';
import { parseAgentDoc, toSubAgentSpecs, SAMPLE_AGENT_DOC } from '@/lib/agent-doc';

// jsdom has no ResizeObserver
beforeEach(() => {
  (globalThis as Record<string, unknown>).ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
});

function sampleSpecs() {
  const res = parseAgentDoc(SAMPLE_AGENT_DOC);
  if (!res.ok) throw new Error('sample doc must parse');
  return { doc: res.doc, specs: toSubAgentSpecs(res.doc) };
}

describe('WorkflowCanvas (DAG mode)', () => {
  it('renders every uploaded agent as a card', () => {
    const { specs } = sampleSpecs();
    render(<WorkflowCanvas workflow={specs} resultsById={{}} activeId={null} />);
    expect(screen.getByText('Ticket Triage')).toBeInTheDocument();
    expect(screen.getByText('KB Researcher')).toBeInTheDocument();
    expect(screen.getByText('Reply Drafter')).toBeInTheDocument();
  });
});

describe('AgentUploadModal', () => {
  it('accepts pasted valid JSON and saves the parsed doc', async () => {
    const onSave = vi.fn();
    render(<AgentUploadModal open onClose={() => {}} onSave={onSave} />);

    const textarea = screen.getByPlaceholderText(/paste your JSON here/i);
    fireEvent.change(textarea, { target: { value: JSON.stringify(SAMPLE_AGENT_DOC) } });

    await waitFor(() => {
      expect(screen.getByText(/Looks good — 3 agents/i)).toBeInTheDocument();
    });
    // agents without a systemPrompt get flagged for prompt generation
    expect(screen.getByText(/verbose\s+baseline prompt will be generated/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /save workflow/i }));
    expect(onSave).toHaveBeenCalledTimes(1);
    const savedDoc = onSave.mock.calls[0][0];
    expect(savedDoc.project).toBe('support-copilot');
    expect(savedDoc.agents).toHaveLength(3);
  });

  it('shows friendly errors for invalid JSON and keeps Save disabled', async () => {
    const onSave = vi.fn();
    render(<AgentUploadModal open onClose={() => {}} onSave={onSave} />);

    const textarea = screen.getByPlaceholderText(/paste your JSON here/i);
    fireEvent.change(textarea, { target: { value: '{ nope' } });

    await waitFor(() => {
      expect(screen.getByText(/Not valid JSON/i)).toBeInTheDocument();
    });
    const save = screen.getByRole('button', { name: /save workflow/i });
    expect(save).toBeDisabled();
    fireEvent.click(save);
    expect(onSave).not.toHaveBeenCalled();
  });

  it('rejects documents with technical fields', async () => {
    render(<AgentUploadModal open onClose={() => {}} onSave={vi.fn()} />);
    const textarea = screen.getByPlaceholderText(/paste your JSON here/i);
    fireEvent.change(textarea, {
      target: { value: JSON.stringify({ project: 'p', agents: [{ name: 'A', expectedTier: 'tier-low' }] }) },
    });
    await waitFor(() => {
      expect(screen.getByText(/Unknown field "expectedTier"/i)).toBeInTheDocument();
    });
  });
});
