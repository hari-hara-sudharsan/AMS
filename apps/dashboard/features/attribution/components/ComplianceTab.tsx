'use client';

/**
 * Tag-compliance and agent-gate view.
 */
import {
  type AgentGateItem,
  type AgentGateResponse,
  type BreakdownDimension,
  type ComplianceResponse,
} from '../../../lib/types';
import { Pencil } from 'lucide-react';
import { DIM_LABELS, DIM_ORDER } from '../lib/dimensions';
import { fmtUsd } from '../lib/format';
import { MultiLineTrend, TREND_COLORS } from './MultiLineTrend';
import { Empty, Loading } from './Placeholders';

export function ComplianceTab({ data, gate, loading, onFixAgent }: {
  data: ComplianceResponse | null;
  gate: AgentGateResponse | null;
  loading: boolean;
  onFixAgent: (agent: AgentGateItem) => void;
}) {
  if (loading) return <Loading />;
  if (!data) return <Empty msg="No data." />;

  const covColor = (p: number) => p >= 95 ? 'text-emerald-600' : p >= 85 ? 'text-amber-500' : 'text-red-500';
  const dims = data.dimensions;
  const trendDates = data.trend.map(t => t.date);
  const trendSeries = DIM_ORDER.map(d => ({
    name: DIM_LABELS[d],
    values: data.trend.map(t => t.coverage[d] ?? 0),
  }));

  return (
    <div className="space-y-4">
      {/* Coverage cards */}
      <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
        {dims.map(d => {
          const delta = d.delta_pp;
          return (
            <div key={d.dimension} className="bg-white border border-slate-200 rounded-xl px-4 py-3">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-600">{DIM_LABELS[d.dimension as BreakdownDimension] ?? d.dimension}</span>
                {delta !== null && delta !== undefined && (
                  <span className={`text-[10px] font-semibold ${delta >= 0 ? 'text-emerald-600' : 'text-red-500'}`}>
                    {delta >= 0 ? '▲' : '▼'} {Math.abs(delta).toFixed(1)}pp
                  </span>
                )}
              </div>
              <p className={`text-2xl font-bold tabular-nums ${covColor(d.coverage_pct)}`}>{d.coverage_pct}%</p>
              <p className="text-[11px] text-slate-400">Miss: {d.miss_pct}% · {fmtUsd(d.dollar_impact_usd)} at risk</p>
            </div>
          );
        })}
      </div>

      {/* Coverage trend */}
      <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
        <h3 className="text-sm font-semibold text-slate-800">Tag Coverage Trend</h3>
        <p className="text-xs text-slate-400 mb-1">All tags across the selected window. A sudden step down = new non-compliant agents.</p>
        <MultiLineTrend dates={trendDates} series={trendSeries} />
        <div className="flex flex-wrap gap-3 mt-1">
          {trendSeries.map((s, i) => (
            <span key={s.name} className="flex items-center gap-1 text-[10px] text-slate-500">
              <span className="w-2 h-2 rounded-full" style={{ background: TREND_COLORS[i % TREND_COLORS.length] }} /> {s.name}
            </span>
          ))}
        </div>
      </div>

      {/* Agent gate */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3">
          <h3 className="text-sm font-semibold text-slate-800">Agent Compliance Gate</h3>
          <p className="text-xs text-slate-400">
            {gate ? `${gate.non_compliant} of ${gate.total} agents shipped without full tag coverage.` : 'Agents and their tag compliance.'}
          </p>
        </div>
        {!gate ? <Loading /> : gate.agents.length === 0 ? <Empty msg="No agents observed in this window." /> : (
          <div className="divide-y divide-slate-100">
            {gate.agents.map(a => (
              <div key={a.agent_name} className="px-4 py-2.5 flex items-center gap-3">
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-xs font-semibold text-slate-700 truncate">{a.agent_name}</span>
                    {a.team && <span className="text-[10px] text-slate-400">· {a.team}</span>}
                  </div>
                  {a.compliant
                    ? <span className="text-[11px] text-emerald-600">Compliant</span>
                    : <span className="text-[11px] text-red-500">Missing tags: {a.missing_tags.join(', ')}</span>}
                </div>
                <span className="text-xs font-mono text-slate-500">{fmtUsd(a.cost_usd)}</span>
                <button
                  type="button"
                  onClick={() => onFixAgent(a)}
                  className="rounded-md p-1.5 text-slate-400 transition-colors hover:bg-slate-100 hover:text-indigo-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-300 focus-visible:ring-offset-2"
                  aria-label={`Edit tags for ${a.agent_name}`}
                >
                  <Pencil size={14} strokeWidth={2} />
                </button>
                {a.compliant ? (
                  <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                    OK
                  </span>
                ) : (
                  <span className="rounded-full bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-red-700 ring-1 ring-red-200">
                    Fix
                  </span>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

// ===========================================================================
// Page
// ===========================================================================
