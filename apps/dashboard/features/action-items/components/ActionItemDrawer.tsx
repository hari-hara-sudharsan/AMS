'use client'
import { useEffect, useState } from 'react'
import { Badge, Text } from '@tremor/react'
import { ApplyButton } from './ApplyButton'
import { ConfigPayload } from './ConfigPayload'
import { DetectionEvidenceButton } from './DetectionEvidenceButton'
import { api } from '@/lib/api'
import type { ActionItemDetailResponse, QualityRisk } from '@/lib/types'

import { effectiveSavingsYr } from '@/lib/savings'
import type { ActionItemRow } from '@/lib/types'

interface Props {
  item: ActionItemDetailResponse | null
  projectId?: string
  onClose: () => void
  onRefresh: () => void
}

const RISK_COLORS: Record<string, 'emerald' | 'yellow' | 'orange' | 'red'> = {
  none: 'emerald',
  eval_required: 'emerald',
  high: 'red',
}

const RISK_LABELS: Record<string, string> = {
  none: 'No quality risk',
  eval_required: 'Eval required before applying',
  high: 'High risk — manual review recommended',
}

const KIND_LABELS: Record<string, string> = {
  model_downgrade: 'Model Downgrade',
  prompt_compress: 'Prompt Compression',
  batch_candidate: 'Batch Candidate',
  runaway_risk: 'Runaway Risk',
  governance_gap: 'Governance Gap',
  untagged_spend: 'Untagged Spend',
  enable_cache: 'Enable Cache',
  cache_drift: 'Cache Drift',
  reasoning_effort_tuning: 'Reasoning Effort Tuning',
  verbose_output_detection: 'Verbose Output Detection',
  multi_agent_context_optimization: 'Multi-Agent Context Optimization',
  multi_agent_orchestration_optimization: 'Multi-Agent Orchestration Optimization',
  multi_agent_optimization: 'Multi-Agent Handoff Optimization',
  swarm_duplicate_work_detection: 'Swarm Duplicate Work Detection',
}

function fmtSavingsYr(v: number): string {
  if (v >= 1000) return `$${(v / 1000).toFixed(1)}K/yr`
  if (v >= 1) return `$${v.toFixed(2)}/yr`
  if (v > 0) return `$${v.toFixed(4)}/yr`
  return '—'
}

export function ActionItemDrawer({ item, projectId, onClose, onRefresh }: Props) {
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    if (item) {
      setVisible(true)
    } else {
      setVisible(false)
    }
  }, [item])

  const handleClose = () => {
    setVisible(false)
    setTimeout(onClose, 200)
  }

  if (!item && !visible) return null
  const rationale = item?.rationale == null ? '' : String(item.rationale)
  const detectionEvidence = item?.payload?.detection_evidence
  const evidenceObject = detectionEvidence && typeof detectionEvidence === 'object'
    ? detectionEvidence as { aggregate_overlap_ratio?: unknown }
    : null

  return (
    <>
      <div
        className={`fixed inset-0 z-40 bg-black/30 transition-opacity duration-200 ${visible ? 'opacity-100' : 'opacity-0'}`}
        onClick={handleClose}
      />
      <div
        className={`fixed inset-y-0 right-0 z-50 w-full max-w-lg overflow-y-auto bg-white shadow-2xl transition-transform duration-200 ${visible ? 'translate-x-0' : 'translate-x-full'}`}
      >
        {item && (
          <div className="flex h-full flex-col">
            <div className="flex items-center justify-between px-6 py-4">
              <div className="flex items-center gap-3">
                <Badge color="blue">{KIND_LABELS[item.kind] ?? item.kind}</Badge>
                <Badge color={RISK_COLORS[item.quality_risk] ?? 'gray'}>
                  {item.quality_risk}
                </Badge>
              </div>
              <button
                onClick={handleClose}
                className="rounded p-1 text-gray-400 hover:bg-gray-100 hover:text-gray-600"
              >
                <svg xmlns="http://www.w3.org/2000/svg" className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M6 18L18 6M6 6l12 12" />
                </svg>
              </button>
            </div>

            <div className="flex-1 space-y-5 px-6 pb-6">
              {/* Scope */}
              <div>
                <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Scope</Text>
                <div className="mt-1 flex flex-wrap gap-2">
                  {Object.entries(item.scope ?? {}).map(([k, v]) => (
                    <span key={k} className="rounded bg-gray-100 px-2 py-0.5 font-mono text-xs text-gray-700">
                      {k}: {String(v)}
                    </span>
                  ))}
                </div>
              </div>

              {/* Rationale */}
              {rationale && (
                <div>
                  <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Rationale</Text>
                  <p className="mt-1 text-sm text-gray-700">{rationale}</p>
                </div>
              )}

              {Boolean(detectionEvidence) && (
                <div>
                  <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Detection Evidence</Text>
                  <div className="mt-1">
                    <DetectionEvidenceButton
                      evidence={detectionEvidence}
                      feature={String(item.scope?.feature ?? item.kind)}
                      aggregateOverlap={
                        evidenceObject && evidenceObject.aggregate_overlap_ratio !== undefined
                          ? Number(evidenceObject.aggregate_overlap_ratio)
                          : null
                      }
                    />
                  </div>
                </div>
              )}

              {/* Savings + risk */}
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Est. Savings</Text>
                  <p className="mt-1 text-lg font-semibold text-emerald-600">{fmtSavingsYr(effectiveSavingsYr(item as unknown as ActionItemRow))}</p>
                </div>
                <div>
                  <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Quality Risk</Text>
                  <p className="mt-1 text-sm text-gray-700">{RISK_LABELS[item.quality_risk] ?? item.quality_risk}</p>
                </div>
              </div>

              {/* Payload */}
              <div>
                <Text className="text-xs font-medium uppercase tracking-wide text-gray-400">Config Payload</Text>
                <div className="mt-1">
                  <ConfigPayload payload={item.payload} />
                </div>
              </div>

              {/* Timestamps */}
              {item.created_at && (
                <Text className="text-xs text-gray-400">
                  Created {new Date(item.created_at).toLocaleString()}
                </Text>
              )}
            </div>

            {/* Actions */}
            {item.status === 'open' && (
              <div className="flex gap-3 px-6 py-4 shadow-[0_-1px_0_0_#e5e7eb]">
                <ApplyButton
                  id={item.id}
                  kind={item.kind}
                  qualityRisk={item.quality_risk as QualityRisk}
                  onApply={async (id) => { await api.actionItems.apply(id, projectId); onRefresh() }}
                />
              </div>
            )}
          </div>
        )}
      </div>
    </>
  )
}
