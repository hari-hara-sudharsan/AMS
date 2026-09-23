import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { BudgetBurnPanel } from '@/components/metrics/BudgetBurnPanel'
import type { CostTrendSeriesResponse, CostPerTaskResponse } from '@/lib/types'

const baseTrendSeries: CostTrendSeriesResponse = {
  project: 'test',
  window_from: '2026-06-01T00:00:00Z',
  window_to: '2026-06-08T00:00:00Z',
  series: [],
}

const baseCostPerTask: CostPerTaskResponse = {
  project: 'test',
  feature: 'all',
  window_from: '2026-06-01T00:00:00Z',
  window_to: '2026-06-08T00:00:00Z',
  cost_per_task_usd: 0.005,
  total_cost_usd: 5.00,
  task_count: 100,
  truncated: false,
}

describe('BudgetBurnPanel', () => {
  it('renders Budget Cap column with formatted value when budgetCapUsd is a number', () => {
    render(
      <BudgetBurnPanel
        trendSeries={baseTrendSeries}
        costPerTask={baseCostPerTask}
        budgetCapUsd={500}
      />
    )
    expect(screen.getByText('Budget Cap')).toBeInTheDocument()
    expect(screen.getByText('$500.00')).toBeInTheDocument()
  })

  it('renders em-dash placeholder when budgetCapUsd is null', () => {
    render(
      <BudgetBurnPanel
        trendSeries={baseTrendSeries}
        costPerTask={baseCostPerTask}
        budgetCapUsd={null}
      />
    )
    expect(screen.getByText('Budget Cap')).toBeInTheDocument()
    // em-dash placeholder
    const emDashes = screen.getAllByText('—')
    expect(emDashes.length).toBeGreaterThan(0)
  })

  it('renders a 4-column grid (grid-cols-4)', () => {
    const { container } = render(
      <BudgetBurnPanel
        trendSeries={baseTrendSeries}
        costPerTask={baseCostPerTask}
        budgetCapUsd={200}
      />
    )
    const gridDiv = container.querySelector('.grid-cols-4')
    expect(gridDiv).not.toBeNull()
  })

  it('does NOT use border-left accent bar', () => {
    const { container } = render(
      <BudgetBurnPanel
        trendSeries={baseTrendSeries}
        costPerTask={baseCostPerTask}
        budgetCapUsd={200}
      />
    )
    // No element should have a border-l-* class
    const allElements = container.querySelectorAll('[class]')
    allElements.forEach(el => {
      const classList = el.getAttribute('class') ?? ''
      expect(classList).not.toMatch(/\bborder-l[\s-]/)
    })
  })

  it('renders monthly limit subtitle in Budget Cap column', () => {
    render(
      <BudgetBurnPanel
        trendSeries={baseTrendSeries}
        costPerTask={baseCostPerTask}
        budgetCapUsd={1000}
      />
    )
    expect(screen.getByText('monthly limit')).toBeInTheDocument()
  })
})
