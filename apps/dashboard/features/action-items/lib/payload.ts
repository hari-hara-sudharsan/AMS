/**
 * Pure helpers for reading an action item's payload.
 *
 * Extracted from the 1,676-line ActionItemModal (ADR-0010 Phase 4). No React,
 * no side effects -- safe to unit test directly.
 */
import { type ActionItemDetailResponse, type PerTraceScore } from '@/lib/types';

export const NO_APPLY_LEVER_KEYS = new Set(['batch', 'output-optimization', 'multi-agent-optimization']);

// Annual call volume used to turn a per-call cost delta into a "/yr" figure.
// Uses the rule-reported calls_per_day when the payload has one (model_downgrade,
// prompt_compress); falls back to the same conservative assumption the backend
// uses when it can't observe real traffic (see model_downgrade.py calls_per_day
// fallback = 50/day).

export const FALLBACK_CALLS_PER_DAY = 50;

export function annualCallVolume(payload: Record<string, unknown> | null | undefined): number {
  const p = (payload ?? {}) as Record<string, unknown>;
  const callsPerDay = typeof p.calls_per_day === 'number' && p.calls_per_day > 0 ? p.calls_per_day : FALLBACK_CALLS_PER_DAY;
  return callsPerDay * 365;
}

export function agentName(item: ActionItemDetailResponse): string {
  const s = item.scope as Record<string, string>;
  return s?.agent_name ?? s?.feature ?? s?.model ?? item.kind;
}

// The eval gate persists its results on the action item payload (`_eval_*`), which
// is already loaded with the item — so the evidence button can render instantly
// without a second /eval-score round-trip. These read those persisted fields.

export function payloadPerTraceScores(item: ActionItemDetailResponse): PerTraceScore[] | undefined {
  const raw = (item.payload as Record<string, unknown>)?._eval_trace_scores;
  return Array.isArray(raw) ? (raw as PerTraceScore[]) : undefined;
}

export function payloadEvalScore(item: ActionItemDetailResponse): number | null {
  const raw = (item.payload as Record<string, unknown>)?._eval_score;
  return typeof raw === 'number' ? raw : null;
}

export function payloadEvalScoreAt(item: ActionItemDetailResponse): string | null {
  const raw = (item.payload as Record<string, unknown>)?._eval_score_at;
  return typeof raw === 'string' ? raw : null;
}

export const INTERNAL_KEYS = new Set([
  '_litellm_endpoint', 'cache_params', 'enable_semantic_cache', 'enable_compression',
  'route', 'savings_band', 'compressed_user_preview', 'compressed_system_preview',
  'low_confidence', 'similarity_threshold',
]);

export function pct(n: number): string { return `${Math.round(n * 100)}%`; }

export function tokenStr(n: number): string { return `${Math.round(n).toLocaleString()} tokens`; }

export function effectiveSavingsBand(item: ActionItemDetailResponse): { low: number; mid: number; high: number } {
  const b = (item.payload as Record<string, unknown>)?.savings_band as Record<string, number> | undefined;
  return { low: b?.low ?? 0, mid: b?.mid ?? 0, high: b?.high ?? 0 };
}
