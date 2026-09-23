import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import AgentsPage from '@/app/(demo)/agents/page';

vi.mock('next/navigation', () => ({
  useRouter: () => ({ refresh: vi.fn(), push: vi.fn() }),
}));

const ACTIVE_PENDING = [
  {
    fingerprint: 'fp-active',
    project_key: 'acme-corp',
    status: 'active' as const,
    confidence: 0.85,
    source: 'heuristic',
    tags: {
      'ae.agent_name': 'Support Bot',
      'ae.project': 'acme-corp',
      'ae.environment': 'production',
      'ae.team': 'infra',
      'ae.feature': 'support',
      'ae.usecase': 'triage',
    },
    sample_system_prompt: 'You help support users.',
  },
];

const UNRESOLVED_PENDING = [
  {
    fingerprint: 'fp-pending',
    project_key: 'acme-corp',
    status: 'pending' as const,
    tags: { 'ae.agent_name': 'Mystery Bot', 'ae.project': 'acme-corp' },
    sample_system_prompt: 'You are not fully tagged.',
  },
];

function mockPageFetch(pendingPayload: unknown[]) {
  vi.spyOn(globalThis, 'fetch').mockImplementation(async input => {
    const url = String(input);
    if (url.includes('/api/metrics/projects')) {
      return new Response(JSON.stringify({ projects: [] }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    if (url.includes('/api/discovery/pending')) {
      return new Response(JSON.stringify(pendingPayload), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(JSON.stringify({}), {
      status: 200,
      headers: { 'Content-Type': 'application/json' },
    });
  });
}

describe('AgentsPage discovery registration wiring', () => {
  beforeEach(() => {
    if (typeof sessionStorage !== 'undefined') sessionStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('banner active suggestions open the review-only modal', async () => {
    mockPageFetch(ACTIVE_PENDING);
    render(<AgentsPage />);

    fireEvent.click(await screen.findByRole('button', { name: /^review$/i }));

    expect(await screen.findByRole('heading', { name: 'Review auto-classified agents' })).toBeInTheDocument();
    expect(screen.queryByText('Manual builder')).not.toBeInTheDocument();
    expect(screen.queryByText('Upload / paste')).not.toBeInTheDocument();
  });

  it('banner pending-only payload opens register modal prefilled', async () => {
    mockPageFetch(UNRESOLVED_PENDING);
    render(<AgentsPage />);

    fireEvent.click(await screen.findByRole('button', { name: /register project/i }));

    expect(await screen.findByRole('heading', { name: 'Register project & agents' })).toBeInTheDocument();
    expect(screen.getByDisplayValue('Mystery Bot')).toBeInTheDocument();
    expect(screen.queryByText('Review auto-classified agents')).not.toBeInTheDocument();
  });

  it('agents page has no register button — pre-registration lives on Settings', async () => {
    mockPageFetch([]);
    render(<AgentsPage />);

    await screen.findByRole('heading', { name: 'Agents' });
    expect(await screen.findByText('No agent/feature data')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /register agents/i })).not.toBeInTheDocument();
  });
});
