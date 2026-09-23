export type TimeWindow = '24h' | '7d' | '30d' | '90d' | 'mtd' | 'qtd' | 'ytd'

export const DEFAULT_TIME_WINDOW: TimeWindow = '7d'

export const TIME_WINDOW_OPTIONS: { value: TimeWindow; label: string }[] = [
  { value: '7d',  label: 'Last 7D' },
  { value: 'mtd', label: 'MTD' },
  { value: 'qtd', label: 'QTD' },
  { value: 'ytd', label: 'YTD' },
  { value: '30d', label: 'Last 30D' },
]
 
export function windowToIso(window: TimeWindow): { from: string; to: string } {
  const to = new Date()
  const from = new Date(to)
  switch (window) {
    case '24h': from.setHours(from.getHours() - 24); break
    case '7d':  from.setDate(from.getDate() - 7);    break
    case '30d': from.setDate(from.getDate() - 30);   break
    case '90d': from.setDate(from.getDate() - 90);   break
    case 'mtd': from.setDate(1); from.setHours(0, 0, 0, 0); break
    case 'qtd': {
      const q = Math.floor(from.getMonth() / 3)
      from.setMonth(q * 3, 1)
      from.setHours(0, 0, 0, 0)
      break
    }
    case 'ytd': from.setMonth(0, 1); from.setHours(0, 0, 0, 0); break
  }
  return { from: from.toISOString(), to: to.toISOString() }
}
 
export function getPriorWindow(from: string, to: string): { from: string; to: string } {
  const fromMs = new Date(from).getTime()
  const toMs   = new Date(to).getTime()
  const delta  = toMs - fromMs
  return {
    from: new Date(fromMs - delta).toISOString(),
    to:   new Date(toMs   - delta).toISOString(),
  }
}
 
export function windowLabel(window: TimeWindow): string {
  return TIME_WINDOW_OPTIONS.find(o => o.value === window)?.label ?? window.toUpperCase()
}
 
export function daysBetween(from: string, to: string): number {
  return Math.max(1, Math.round((new Date(to).getTime() - new Date(from).getTime()) / 86_400_000))
}
 
export function daysInMonth(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth() + 1, 0).getDate()
}
 
export interface DailySeriesPoint {
  date: string
  cost_usd: number
  task_count: number
  token_count: number
  input_tokens: number
  output_tokens: number
  cache_hit_count: number
}
 
/**
 * Slice a wide daily-series array to the given window without a network call.
 * Only for additive metrics (cost, tasks, tokens) — not percentiles.
 */
export function sliceDailySeries(
  series: DailySeriesPoint[],
  window: TimeWindow,
): DailySeriesPoint[] {
  const { from } = windowToIso(window)
  const cutoff = from.slice(0, 10) // YYYY-MM-DD
  return series.filter(pt => pt.date >= cutoff)
}
 
/**
 * Aggregate sliced daily-series rows into additive KPI totals.
 */
export function aggregateDailySeries(series: DailySeriesPoint[]): {
  total_cost_usd: number
  task_count: number
  total_tokens: number
  input_tokens: number
  output_tokens: number
  cache_hit_count: number
} {
  return series.reduce(
    (acc, pt) => ({
      total_cost_usd: acc.total_cost_usd + pt.cost_usd,
      task_count: acc.task_count + pt.task_count,
      total_tokens: acc.total_tokens + pt.token_count,
      input_tokens: acc.input_tokens + pt.input_tokens,
      output_tokens: acc.output_tokens + pt.output_tokens,
      cache_hit_count: acc.cache_hit_count + pt.cache_hit_count,
    }),
    { total_cost_usd: 0, task_count: 0, total_tokens: 0, input_tokens: 0, output_tokens: 0, cache_hit_count: 0 },
  )
}
 
 