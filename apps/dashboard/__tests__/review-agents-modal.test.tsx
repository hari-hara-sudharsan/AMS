import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { ReviewAgentsModal } from '@/components/agents/ReviewAgentsModal';

const refreshMock = vi.fn();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: refreshMock }),
}));

beforeEach(() => {
  if (typeof sessionStorage !== 'undefined') sessionStorage.clear();
});

afterEach(() => {
  vi.restoreAllMocks();
  refreshMock.mockClear();
});

const ACTIVE_PREFILL = [
  {
    fingerprint: 'fp-abc123',
    project_key: 'acme-corp',
    status: 'active' as const,
    confidence: 0.85,
    source: 'heuristic',
    tag_provenance: {
      'ae.agent_name': { source: 'capture', confidence: 1 },
      'ae.feature': { source: 'heuristic', confidence: 0.72 },
    },
    tags: {
      'ae.agent_name': 'Support Bot',
      'ae.project': 'acme-corp',
      'ae.environment': 'production',
      'ae.team': 'infra',
      'ae.feature': 'support',
      'ae.usecase': 'triage',
    },
    sample_system_prompt: 'You are a support bot that handles inbound tickets. Use concise responses.',
  },
];

const MULTI_ACTIVE_PREFILL = [
  ...ACTIVE_PREFILL,
  {
    fingerprint: 'fp-def456',
    project_key: 'acme-corp',
    status: 'active' as const,
    confidence: 0.71,
    source: 'llm',
    tags: {
      'ae.agent_name': 'Claims Bot',
      'ae.project': 'acme-corp',
      'ae.environment': 'production',
      'ae.team': 'claims',
      'ae.feature': 'claims',
      'ae.usecase': 'triage',
    },
    sample_system_prompt: 'You classify insurance claims.',
  },
];

const PENDING_PREFILL = [
  {
    fingerprint: 'fp-pending',
    project_key: 'acme-corp',
    status: 'pending' as const,
    tags: { 'ae.agent_name': 'Mystery Bot', 'ae.project': 'acme-corp' },
    sample_system_prompt: 'You are partially tagged.',
  },
];

describe('ReviewAgentsModal', () => {
  it('does not render when open=false', () => {
    const { container } = render(
      <ReviewAgentsModal open={false} onClose={vi.fn()} items={ACTIVE_PREFILL} />,
    );
    expect(container.firstChild).toBeNull();
  });

  it('renders review-only UI with prefilled suggested tags and system prompt', async () => {
    render(<ReviewAgentsModal open onClose={vi.fn()} items={ACTIVE_PREFILL} />);

    await waitFor(() => screen.getByText('Review auto-classified agents'));
    expect(screen.queryByText('Manual builder')).not.toBeInTheDocument();
    expect(screen.queryByText('Upload / paste')).not.toBeInTheDocument();
    expect(screen.getByDisplayValue('Support Bot')).toBeInTheDocument();
    expect(screen.getByDisplayValue('support')).toBeInTheDocument();
    expect(screen.getByDisplayValue('infra')).toBeInTheDocument();
    expect(screen.getByText(/Use concise responses/i)).toBeInTheDocument();
  });

  it('renders review agents as an accessible accordion', async () => {
    render(<ReviewAgentsModal open onClose={vi.fn()} items={MULTI_ACTIVE_PREFILL} />);

    const firstHeader = await screen.findByRole('button', { name: /Support Bot/i });
    const secondHeader = screen.getByRole('button', { name: /Claims Bot/i });
    expect(firstHeader).toHaveAttribute('aria-expanded', 'true');
    expect(secondHeader).toHaveAttribute('aria-expanded', 'false');
    expect(screen.getByDisplayValue('Support Bot')).toBeInTheDocument();
    expect(screen.queryByDisplayValue('Claims Bot')).not.toBeInTheDocument();

    fireEvent.click(secondHeader);
    await waitFor(() => expect(secondHeader).toHaveAttribute('aria-expanded', 'true'));
    expect(screen.getByDisplayValue('Claims Bot')).toBeInTheDocument();

    fireEvent.click(firstHeader);
    await waitFor(() => expect(firstHeader).toHaveAttribute('aria-expanded', 'false'));
  });

  it('highlights traffic-present tags but not heuristic inferred tags', async () => {
    render(<ReviewAgentsModal open onClose={vi.fn()} items={ACTIVE_PREFILL} />);

    const agentName = await screen.findByLabelText('ae.agent_name');
    const feature = screen.getByLabelText('ae.feature');
    expect(agentName).toHaveClass('bg-emerald-50');
    expect(screen.getByText(/from traffic/i)).toBeInTheDocument();
    expect(feature).not.toHaveClass('bg-emerald-50');
  });

  it('posts accept action from the review modal', async () => {
    const onClose = vi.fn();
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ results: [{ fingerprint: 'fp-abc123', status: 'accepted' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    render(<ReviewAgentsModal open onClose={onClose} items={ACTIVE_PREFILL} />);
    await waitFor(() => screen.getByRole('button', { name: /accept suggestion/i }));
    fireEvent.click(screen.getByRole('button', { name: /accept suggestion/i }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(
      '/api/discovery/review',
      expect.objectContaining({ method: 'POST' }),
    ));
    const callBody = JSON.parse(fetchMock.mock.calls[0][1]!.body as string);
    expect(callBody).toEqual({ items: [{ fingerprint: 'fp-abc123', action: 'accept' }] });
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(refreshMock).toHaveBeenCalled();
  });

  it('posts rename with only edited tags when saving review changes', async () => {
    const fetchMock = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ results: [{ fingerprint: 'fp-abc123', status: 'renamed' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    render(<ReviewAgentsModal open onClose={vi.fn()} items={ACTIVE_PREFILL} />);
    await waitFor(() => screen.getByDisplayValue('Support Bot'));
    fireEvent.change(screen.getByDisplayValue('Support Bot'), { target: { value: 'Support Desk' } });
    fireEvent.click(screen.getByRole('button', { name: /save changes/i }));

    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const callBody = JSON.parse(fetchMock.mock.calls[0][1]!.body as string);
    expect(callBody).toEqual({
      items: [
        {
          fingerprint: 'fp-abc123',
          action: 'rename',
          tags: { 'ae.agent_name': 'Support Desk' },
        },
      ],
    });
  });

  it('offers registration for unresolved pending items after mixed review completes', async () => {
    const onRegisterPending = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ results: [{ fingerprint: 'fp-abc123', status: 'accepted' }] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );

    render(
      <ReviewAgentsModal
        open
        onClose={vi.fn()}
        items={ACTIVE_PREFILL}
        pendingRegistrationItems={PENDING_PREFILL}
        onRegisterPending={onRegisterPending}
      />,
    );
    await waitFor(() => screen.getByRole('button', { name: /accept suggestion/i }));
    fireEvent.click(screen.getByRole('button', { name: /accept suggestion/i }));

    const switchButton = await screen.findByRole('button', { name: /1 unresolved agent need registration/i });
    fireEvent.click(switchButton);
    expect(onRegisterPending).toHaveBeenCalledWith(PENDING_PREFILL);
  });
});
