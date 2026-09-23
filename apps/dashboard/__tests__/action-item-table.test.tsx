import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ActionItemTable } from '@/features/action-items/components/ActionItemTable'
import { api } from '@/lib/api'
import type { ActionItemRow } from '@/lib/types'

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
}))

vi.mock('@/lib/api', () => ({
  api: {
    actionItems: {
      apply: vi.fn(),
      dismiss: vi.fn(),
      revert: vi.fn(),
      list: vi.fn(),
      get: vi.fn(),
    },
    scheduler: {
      status: vi.fn(),
    },
  },
}))

const openItemNone: ActionItemRow = {
  id: 'item-1', project_id: 'checkout', kind: 'runaway_risk', scope: { feature: 'cart' },
  est_savings_usd_yr: 1200, quality_risk: 'none', status: 'open', payload: { cap: 5.0 },
  created_at: '2024-01-01T00:00:00Z', resolved_at: null,
}

const openItemEvalRequired: ActionItemRow = {
  id: 'item-2', project_id: 'checkout', kind: 'model_downgrade', scope: {},
  est_savings_usd_yr: 4500, quality_risk: 'eval_required', status: 'open',
  payload: { model: 'tier-mid' }, created_at: '2024-01-01T00:00:00Z', resolved_at: null,
}

const appliedItem: ActionItemRow = {
  id: 'item-3', project_id: 'checkout', kind: 'enable_cache', scope: {},
  est_savings_usd_yr: 800, quality_risk: 'none', status: 'applied',
  payload: { cache_enabled: true, route: 'cart' }, created_at: null, resolved_at: '2024-01-02T00:00:00Z',
}

describe('ActionItemTable (UI-03)', () => {
  const onRefresh = vi.fn()

  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(api.actionItems.apply).mockResolvedValue({
      id: 'item-1', status: 'applied', litellm_response: null, warn: null,
    })
    vi.mocked(api.actionItems.dismiss).mockResolvedValue({
      ...openItemNone, status: 'dismissed',
    })
    vi.mocked(api.actionItems.revert).mockResolvedValue({
      id: 'item-3', status: 'reverted', warn: null,
    })
    vi.mocked(api.actionItems.list).mockResolvedValue({ items: [appliedItem], total: 1 })
    vi.mocked(api.scheduler.status).mockResolvedValue({ last_run_at: null, next_run_at: null, last_item_count: null, last_error: null })
  })

  it('shows empty state when no items', () => {
    render(<ActionItemTable items={[]} onRefresh={onRefresh} />)
    expect(screen.getByText('No open action items')).toBeInTheDocument()
  })

  it('Apply button is enabled for quality_risk=none item', () => {
    render(<ActionItemTable items={[openItemNone]} onRefresh={onRefresh} />)
    // runaway_risk lives under the 'Batching' category tab, not the default 'routing'.
    fireEvent.click(screen.getAllByRole('button', { name: /Batching/i })[0])
    const applyBtn = screen.getByRole('button', { name: /Apply Change — runaway_risk/i })
    expect(applyBtn).not.toBeDisabled()
    expect(applyBtn.getAttribute('aria-disabled')).not.toBe('true')
  })

  it('Apply button is disabled (aria-disabled) for eval_required item', () => {
    render(<ActionItemTable items={[openItemEvalRequired]} onRefresh={onRefresh} />)
    const applyBtn = screen.getByRole('button', { name: /Apply blocked — eval required for model_downgrade/i })
    expect(applyBtn).toBeDisabled()
    // Tooltip text
    expect(applyBtn.getAttribute('title')).toMatch(/Eval score required/i)
  })

  it('clicking Apply calls api.actionItems.apply and then onRefresh', async () => {
    render(<ActionItemTable items={[openItemNone]} onRefresh={onRefresh} />)
    // runaway_risk lives under the 'Batching' category tab, not the default 'routing'.
    fireEvent.click(screen.getAllByRole('button', { name: /Batching/i })[0])
    const applyBtn = screen.getByRole('button', { name: /Apply Change — runaway_risk/i })
    fireEvent.click(applyBtn)
    await waitFor(() => {
      expect(vi.mocked(api.actionItems.apply)).toHaveBeenCalledWith('item-1', undefined, undefined)
      expect(onRefresh).toHaveBeenCalled()
    })
  })

  it('applied item appears in History tab', async () => {
    const user = userEvent.setup()
    render(<ActionItemTable items={[appliedItem]} onRefresh={onRefresh} />)
    await user.click(screen.getByRole('button', { name: /History/i }))
    expect(await screen.findByText('Enable Cache')).toBeInTheDocument()
    expect(screen.getByText('applied')).toBeInTheDocument()
  })

  it('applied item shows savings in History tab', async () => {
    const user = userEvent.setup()
    render(<ActionItemTable items={[appliedItem]} onRefresh={onRefresh} />)
    await user.click(screen.getByRole('button', { name: /History/i }))
    expect(await screen.findByText('$800/yr')).toBeInTheDocument()
  })

  it('applied item shows Revert button in History tab', async () => {
    const user = userEvent.setup()
    render(<ActionItemTable items={[appliedItem]} onRefresh={onRefresh} />)
    await user.click(screen.getByRole('button', { name: /History/i }))
    expect(await screen.findByRole('button', { name: /Revert/i })).toBeInTheDocument()
  })

  it('shows error callout on apply failure', async () => {
    vi.mocked(api.actionItems.apply).mockRejectedValue(Object.assign(new Error('fail'), { status: 500 }))
    render(<ActionItemTable items={[openItemNone]} onRefresh={onRefresh} />)
    // runaway_risk lives under the 'Batching' category tab, not the default 'routing'.
    fireEvent.click(screen.getAllByRole('button', { name: /Batching/i })[0])
    fireEvent.click(screen.getByRole('button', { name: /Apply Change — runaway_risk/i }))
    await waitFor(() => {
      expect(screen.getByText(/Apply failed/i)).toBeInTheDocument()
    })
  })

  it('surfaces a warning banner when apply succeeds with a warn (B7)', async () => {
    const user = userEvent.setup()
    const warnMsg = 'gateway unreachable; item recorded as applied (config not pushed live)'
    vi.mocked(api.actionItems.apply).mockResolvedValue({
      id: 'item-1', status: 'applied', litellm_response: null, warn: warnMsg,
    })
    render(<ActionItemTable items={[openItemNone]} onRefresh={onRefresh} />)
    // runaway_risk lives under the 'Batching' category tab, not the default 'routing'.
    await user.click(screen.getAllByRole('button', { name: /Batching/i })[0])
    fireEvent.click(screen.getByRole('button', { name: /Apply Change — runaway_risk/i }))
    await waitFor(() => {
      expect(screen.getByText(/not pushed live/i)).toBeInTheDocument()
    })
  })
})
