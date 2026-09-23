/**
 * Overview business-rule thresholds, polling cadence and per-kind icons.
 */
import { DEFAULT_TIME_WINDOW, type TimeWindow } from '../../../lib/time'
import {
  AlertTriangle,
  Database,
  FileArchive,
  Layers,
  type LucideIcon,
  RefreshCw,
  Route,
  Shield,
  Sparkles,
  Tags,
} from 'lucide-react'

// Per-kind rule icon (Figma screen-01: each opportunity row leads with an icon
// chip). Fallback is Sparkles for any kind not mapped here.
export const KIND_LUCIDE_ICON: Record<string, LucideIcon> = {
  model_downgrade: Route,
  prompt_compress: FileArchive,
  batch_candidate: Layers,
  enable_cache:    Database,
  cache_drift:     RefreshCw,
  untagged_spend:  Tags,
  governance_gap:  Shield,
  runaway_risk:    AlertTriangle,
}

export const KIND_ICON_FALLBACK: LucideIcon = Sparkles

// The overview shows a fixed last-7-days window (the time-range / Team / Segment
// / Env selectors were removed — one consistent view across the page and the
// Langfuse-sourced Model Usage chart).
export const OVERVIEW_WINDOW: TimeWindow = DEFAULT_TIME_WINDOW

// Business-rule thresholds (named so they aren't unexplained magic numbers).
export const CRITICAL_ANNUAL_USD = 120_000   // an opportunity ≥ this $/yr is flagged "critical"
export const FRONTIER_WARN_PCT = 60          // frontier model share above this = highest-leverage lever

// Manual-sync polling: economics runs the refresh cycle in the background, so we
// poll refresh-status on this cadence up to the cap before giving up.
export const SYNC_POLL_INTERVAL_MS = 3_000
export const SYNC_POLL_MAX_MS = 5 * 60 * 1_000

// "approaching"; above FRONTIER_WARN_PCT is over the highest-leverage threshold.
export const FRONTIER_APPROACH_PCT = 50
