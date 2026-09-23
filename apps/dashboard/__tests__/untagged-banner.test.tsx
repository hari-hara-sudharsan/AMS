import { describe, it, expect, vi, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { UntaggedBanner } from '@/components/agents/UntaggedBanner';

const PENDING = [
  {
    fingerprint: 'fp-abc123',
    project_key: 'my-project',
    tags: { 'ae.agent_name': 'Support Bot', 'ae.project': 'my-project' },
    sample_system_prompt: 'You are a support bot.',
    first_seen: '2026-07-01T00:00:00Z',
    last_seen: '2026-07-20T00:00:00Z',
  },
  {
    fingerprint: 'fp-def456',
    project_key: 'my-project',
    tags: { 'ae.agent_name': 'Triage Agent', 'ae.project': 'my-project' },
    sample_system_prompt: 'You triage tickets.',
    first_seen: '2026-07-01T00:00:00Z',
    last_seen: '2026-07-20T00:00:00Z',
  },
];

const ACTIVE = [
  {
    fingerprint: 'fp-active123',
    project_key: 'my-project',
    status: 'active' as const,
    confidence: 0.85,
    source: 'heuristic',
    tags: {
      'ae.agent_name': 'Support Bot',
      'ae.project': 'my-project',
      'ae.environment': 'production',
      'ae.team': 'infra',
      'ae.feature': 'support',
      'ae.usecase': 'triage',
    },
    sample_system_prompt: 'You are a support bot.',
  },
];

describe('UntaggedBanner', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders nothing when pending list is empty', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify([]), { status: 200, headers: { 'Content-Type': 'application/json' } }),
    );
    const { container } = render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => {
      expect(container.firstChild).toBeNull();
    });
  });

  it('renders nothing when fetch fails', async () => {
    vi.spyOn(globalThis, 'fetch').mockRejectedValueOnce(new Error('network error'));
    const { container } = render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => {
      expect(container.firstChild).toBeNull();
    });
  });

  it('renders nothing when fetch returns non-ok', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify({ error: 'Backend unreachable' }), { status: 503 }),
    );
    const { container } = render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => {
      expect(container.firstChild).toBeNull();
    });
  });

  it('renders count and register link when pending is non-empty', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify(PENDING), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => {
      expect(screen.getByRole('alert')).toBeInTheDocument();
    });
    // The count (2) and text appear in separate elements — check the alert's text content holistically
    expect(screen.getByRole('alert').textContent).toMatch(/2.*unknown agent/i);
    expect(screen.getByRole('button', { name: /register project/i })).toBeInTheDocument();
  });

  it('renders review wording when active unreviewed suggestions are present', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify([...ACTIVE, ...PENDING]), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => screen.getByRole('alert'));

    expect(screen.getByRole('alert').textContent).toMatch(/unknown project detected/i);
    expect(screen.getByRole('alert').textContent).toMatch(/1.*auto-classified/i);
    expect(screen.getByRole('button', { name: /^review$/i })).toBeInTheDocument();
  });

  it('calls onRegister with pending agents when link clicked', async () => {
    const onRegister = vi.fn();
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify(PENDING), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    render(<UntaggedBanner onRegister={onRegister} />);
    await waitFor(() => screen.getByRole('alert'));
    fireEvent.click(screen.getByRole('button', { name: /register project/i }));
    expect(onRegister).toHaveBeenCalledWith(PENDING);
  });

  it('has no dismiss control — the banner is persistent until the list empties', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(
      new Response(JSON.stringify(PENDING), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      }),
    );
    render(<UntaggedBanner onRegister={vi.fn()} />);
    await waitFor(() => screen.getByRole('alert'));
    expect(screen.queryByRole('button', { name: /dismiss/i })).toBeNull();
    // Only the action button is present
    expect(screen.getAllByRole('button')).toHaveLength(1);
  });
});
