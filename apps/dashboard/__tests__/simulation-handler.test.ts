// @vitest-environment node
import { describe, it, expect, beforeEach } from 'vitest'
import { NextRequest } from 'next/server'
import { simulateApiRequest } from '../lib/simulation/handler'
import { resetSimulationState } from '../lib/simulation/data'
import { simulateAgentStep } from '../lib/simulation/agentStepSim'

describe('simulation API handler', () => {
  beforeEach(() => {
    resetSimulationState()
  })

  it('returns mock projects list', async () => {
    const res = await simulateApiRequest(new NextRequest('http://localhost/api/metrics/projects'))
    expect(res?.status).toBe(200)
    const body = await res!.json()
    expect(body.projects).toContain('claims-intake')
  })

  it('returns overview-v2 bundle with action items', async () => {
    const res = await simulateApiRequest(
      new NextRequest('http://localhost/api/metrics/overview-v2?project=claims-intake'),
    )
    const body = await res!.json()
    expect(body.cost_per_task.total_cost_usd).toBeGreaterThan(0)
    expect(body.action_items.items.length).toBeGreaterThan(0)
  })

  it('applies action item after trigger-eval in simulation', async () => {
    const evalRes = await simulateApiRequest(
      new NextRequest('http://localhost/api/action-items/sim-ai-001/trigger-eval', {
        method: 'POST',
      }),
    )
    expect(evalRes?.status).toBe(200)

    const applyRes = await simulateApiRequest(
      new NextRequest('http://localhost/api/action-items/sim-ai-001/apply', { method: 'POST' }),
    )
    expect(applyRes?.status).toBe(200)
    const applied = await applyRes!.json()
    expect(applied.status).toBe('applied')
  })

  it('leaves playground agent-step to its Node route', async () => {
    const res = await simulateApiRequest(
      new NextRequest('http://localhost/api/gateway/agent-step', { method: 'POST', body: '{}' }),
    )
    expect(res).toBeNull()
  })

  it('simulates playground agent-step in the route helper', () => {
    const body = simulateAgentStep({ agentId: 'intake', prompt: 'Test claim', mode: 'optimized', optimize: { routing: true } })
    expect(body.source).toBe('demo')
    expect(body.output).toContain('structured approach')
  })

  it('keeps overview totals consistent with the daily series', async () => {
    const res = await simulateApiRequest(
      new NextRequest('http://localhost/api/metrics/overview-v2?project=retail-banking'),
    )
    const body = await res!.json()
    const seriesCost = body.trend_series.series.reduce((s: number, d: { cost_usd: number }) => s + d.cost_usd, 0)
    expect(body.cost_per_task.total_cost_usd).toBeCloseTo(seriesCost, 0)
    expect(body.action_items.items.every((i: { project_id: string }) => i.project_id === 'retail-banking')).toBe(true)
  })

  it('aggregates all projects when no project is given', async () => {
    const one = await (await simulateApiRequest(
      new NextRequest('http://localhost/api/metrics/cost-per-task?project=claims-intake'),
    ))!.json()
    const all = await (await simulateApiRequest(
      new NextRequest('http://localhost/api/metrics/cost-per-task'),
    ))!.json()
    expect(all.total_cost_usd).toBeGreaterThan(one.total_cost_usd)
  })

  it('serves cached-batch keyed by project and endpoint', async () => {
    const res = await simulateApiRequest(
      new NextRequest('http://localhost/api/metrics/cached-batch?projects=claims-intake,patient-care&endpoints=cost-per-task,trend'),
    )
    const body = await res!.json()
    expect(Object.keys(body.results)).toHaveLength(4)
    expect(body.results['patient-care|trend'].classification).toBeDefined()
  })

  it('blocks apply on eval-required items until the gate runs', async () => {
    const res = await simulateApiRequest(
      new NextRequest('http://localhost/api/action-items/sim-ai-002/apply', { method: 'POST' }),
    )
    expect(res?.status).toBe(422)
  })
})
