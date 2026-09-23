import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { RegisterAgentsModal } from '@/components/agents/RegisterAgentsModal';

// jsdom lacks ResizeObserver (needed by WorkflowCanvas)
beforeEach(() => {
  (globalThis as Record<string, unknown>).ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  };
  // Reset sessionStorage
  if (typeof sessionStorage !== 'undefined') sessionStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
});

const PREFILL = [
  {
    fingerprint: 'fp-abc123',
    project_key: 'acme-corp',
    tags: {
      'ae.agent_name': 'Support Bot',
      'ae.project': 'acme-corp',
      'ae.environment': 'production',
      'ae.team': 'infra',
      'ae.feature': 'support',
      'ae.usecase': 'triage',
    },
    sample_system_prompt: 'You are a support bot that handles inbound tickets.',
    first_seen: '2026-07-01T00:00:00Z',
    last_seen: '2026-07-20T00:00:00Z',
  },
];

describe('RegisterAgentsModal', () => {
  it('does not render when open=false', () => {
    const { container } = render(
      <RegisterAgentsModal open={false} onClose={vi.fn()} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('shows the builder form when open=true with no prefill', async () => {
    render(<RegisterAgentsModal open onClose={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByText('Register project & agents')).toBeInTheDocument();
    });
    expect(screen.getByPlaceholderText(/my-project/i)).toBeInTheDocument();
  });

  it('pre-fills project_key and agent name from pending data', async () => {
    render(<RegisterAgentsModal open onClose={vi.fn()} prefill={PREFILL} />);
    await waitFor(() => {
      expect(screen.getByText('Register project & agents')).toBeInTheDocument();
    });
    // project_key field should be pre-filled
    const projectInputs = screen.getAllByDisplayValue('acme-corp');
    expect(projectInputs.length).toBeGreaterThan(0);
    // agent name field should be pre-filled
    expect(screen.getByDisplayValue('Support Bot')).toBeInTheDocument();
  });

  it('builder → preview shows tag cards for each agent', async () => {
    render(<RegisterAgentsModal open onClose={vi.fn()} prefill={PREFILL} />);
    await waitFor(() => screen.getByText('Register project & agents'));

    // Click "Preview →"
    fireEvent.click(screen.getByRole('button', { name: /preview/i }));

    await waitFor(() => {
      expect(screen.getByText('Preview registration')).toBeInTheDocument();
    });

    // Should show tag pills
    expect(screen.getAllByText('project').length).toBeGreaterThan(0);
    expect(screen.getAllByText('agent_name').length).toBeGreaterThan(0);
    // Agent name visible in a tag card
    expect(screen.getAllByText('Support Bot').length).toBeGreaterThan(0);
  });

  it('no_prompt warning shown for agents without system_prompt', async () => {
    const noPromptPrefill = [
      {
        fingerprint: 'fp-noprompt',
        project_key: 'test-proj',
        tags: { 'ae.agent_name': 'Mystery Bot', 'ae.project': 'test-proj' },
        sample_system_prompt: '',
      },
    ];
    render(<RegisterAgentsModal open onClose={vi.fn()} prefill={noPromptPrefill} />);
    await waitFor(() => screen.getByText('Register project & agents'));

    fireEvent.click(screen.getByRole('button', { name: /preview/i }));
    await waitFor(() => screen.getByText('Preview registration'));

    // Should show the no_prompt status pill (may appear multiple times — just assert ≥1)
    const pills = screen.getAllByText(/no system prompt/i);
    expect(pills.length).toBeGreaterThan(0);
  });

  it('POSTs the correct contract body to /api/discovery/register and shows results', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          project_key: 'acme-corp',
          results: [
            { name: 'Support Bot', fingerprint: 'abc123def456', status: 'registered', tags: {} },
          ],
          warnings: [],
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    );

    render(<RegisterAgentsModal open onClose={vi.fn()} prefill={PREFILL} />);
    await waitFor(() => screen.getByText('Register project & agents'));

    // Go to preview
    fireEvent.click(screen.getByRole('button', { name: /preview/i }));
    await waitFor(() => screen.getByText('Preview registration'));

    // Click Register
    fireEvent.click(screen.getByRole('button', { name: /^register$/i }));

    await waitFor(() => {
      expect(screen.getByText('Registration complete')).toBeInTheDocument();
    });

    // Verify the POST was called with correct body
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/discovery/register',
      expect.objectContaining({
        method: 'POST',
        headers: expect.objectContaining({ 'Content-Type': 'application/json' }),
        body: expect.stringContaining('acme-corp'),
      }),
    );

    const callBody = JSON.parse(fetchMock.mock.calls[0][1]!.body as string);
    expect(callBody.project_key).toBe('acme-corp');
    expect(Array.isArray(callBody.agents)).toBe(true);
    expect(callBody.agents[0].name).toBe('Support Bot');

    // Should show the registered result
    expect(screen.getByText('Support Bot')).toBeInTheDocument();
    expect(screen.getByText('Registered')).toBeInTheDocument();
  });

  it('shows upstream error and stays on preview when register fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ error: 'CP unreachable' }), {
        status: 503,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    render(<RegisterAgentsModal open onClose={vi.fn()} prefill={PREFILL} />);
    await waitFor(() => screen.getByText('Register project & agents'));

    fireEvent.click(screen.getByRole('button', { name: /preview/i }));
    await waitFor(() => screen.getByText('Preview registration'));

    fireEvent.click(screen.getByRole('button', { name: /^register$/i }));

    await waitFor(() => {
      expect(screen.getByText(/CP unreachable/i)).toBeInTheDocument();
    });
    // Still on preview
    expect(screen.getByText('Preview registration')).toBeInTheDocument();
  });

});
