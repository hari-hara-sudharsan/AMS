/**
 * Number/currency formatters for the attribution screen.
 */
import { fmtUsd3 } from '../../../lib/format';

export function fmtUsd(n: number): string {
  return fmtUsd3(n);
}
export function fmtCpt(n: number): string {
  if (n > 0 && n < 0.00005) return '<$0.0000';
  return `$${n.toFixed(4)}`;
}
export function fmtInt(n: number): string {
  return n.toLocaleString();
}
export function fmtTokens(n: number): string {
  if (!n) return '—';
  return Math.round(n).toLocaleString();
}
export function fmtMom(n: number | null): { text: string; cls: string } {
  if (n === null || n === undefined) return { text: '—', cls: 'text-slate-300' };
  const sign = n > 0 ? '+' : '';
  // Rising cost = red, falling cost = green (cost context).
  const cls = n > 0 ? 'text-red-500' : n < 0 ? 'text-emerald-600' : 'text-slate-400';
  return { text: `${sign}${n.toFixed(1)}%`, cls };
}

export function normalizeAgentName(value: string | undefined): string {
  return (value ?? '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
}
