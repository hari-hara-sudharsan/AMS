/**
 * High-precision formatters for the playground (per-call costs are tiny, so we
 * need micro-dollar precision unlike the dashboard-wide `fmt` in lib/format.ts).
 */

export function formatUsd(value: number): string {
  if (value === 0) return '$0.00';
  if (value >= 1) return `$${value.toFixed(2)}`;
  if (value >= 0.01) return `$${value.toFixed(4)}`;
  if (value >= 0.0001) return `$${value.toFixed(6)}`;
  if (value > 0) return `<$0.0001`;
  return '$0.00';
}

export function formatMs(value: number): string {
  return `${Math.round(value)} ms`;
}

export function formatTokens(value: number): string {
  return `${Math.round(value).toLocaleString()} tok`;
}
