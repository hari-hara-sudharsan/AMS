'use client';

/**
 * Per-team chargeback view.
 */
import { type AttributionTrendResponse, type ChargebackResponse, type ChargebackTeamRow } from '../../../lib/types';
import { Fragment, useState } from 'react';
import { fmtCpt, fmtInt, fmtUsd } from '../lib/format';
import { AreaTrend } from './AreaTrend';
import { Empty, Loading } from './Placeholders';

export function ChargebackTab({ data, trend, loading }: {
  data: ChargebackResponse | null; trend: AttributionTrendResponse | null; loading: boolean;
}) {
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const statusBadge = (s: ChargebackTeamRow['status']) => {
    if (s === 'ready') return { txt: 'Chargeback Ready', cls: 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200' };
    if (s === 'partial') return { txt: 'Partial — fix required', cls: 'bg-amber-50 text-amber-700 ring-1 ring-amber-200' };
    return { txt: 'Blocked — chargeback impossible', cls: 'bg-red-50 text-red-700 ring-1 ring-red-200' };
  };

  if (loading) return <Loading />;
  if (!data || data.total_spend_usd === 0) return <Empty msg="No spend in this project and window." />;

  return (
    <div className="space-y-4">
      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
          <p className="text-xs text-slate-500 font-medium">Total Spend</p>
          <p className="text-2xl font-bold text-slate-900 tabular-nums">{fmtUsd(data.total_spend_usd)}</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
          <p className="text-xs text-slate-500 font-medium">Attributed Spend</p>
          <p className="text-2xl font-bold text-emerald-600 tabular-nums">{fmtUsd(data.attributed_spend_usd)}</p>
          <p className="text-xs text-slate-400">{data.attributed_pct}% of total</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
          <p className="text-xs text-slate-500 font-medium">Unattributed Spend</p>
          <p className="text-2xl font-bold text-red-500 tabular-nums">{fmtUsd(data.unattributed_spend_usd)}</p>
          <p className="text-xs text-slate-400">{(100 - data.attributed_pct).toFixed(1)}% blocked</p>
        </div>
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
          <p className="text-xs text-slate-500 font-medium">Chargeback Readiness</p>
          <p className="text-2xl font-bold text-slate-900 tabular-nums">{data.teams_chargeback_ready}<span className="text-slate-300">/{data.teams_total}</span></p>
          <p className="text-xs text-slate-400">teams with full tag coverage</p>
        </div>
      </div>

      {/* Ledger */}
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3">
          <h3 className="text-sm font-semibold text-slate-800">Chargeback Ledger</h3>
          <p className="text-xs text-slate-400">Drillable by team → feature → agent.</p>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="bg-slate-50 text-slate-400 text-[10px] uppercase tracking-wide">
                <th className="text-left px-4 py-2 font-medium">Team / Feature / Agent</th>
                <th className="text-right px-4 py-2 font-medium">Spend</th>
                <th className="text-right px-4 py-2 font-medium">Cost/Task</th>
                <th className="text-right px-4 py-2 font-medium">Tasks</th>
                <th className="text-right px-4 py-2 font-medium">Attribution %</th>
                <th className="text-left px-4 py-2 font-medium">Status</th>
              </tr>
            </thead>
            <tbody>
              {data.ledger.map(t => {
                const sb = statusBadge(t.status);
                const isOpen = open[t.team];
                return (
                  <Fragment key={t.team}>
                    <tr className="border-t border-slate-100 cursor-pointer hover:bg-slate-50" onClick={() => setOpen(o => ({ ...o, [t.team]: !o[t.team] }))}>
                      <td className="px-4 py-2.5 font-medium text-slate-700">
                        <span className="inline-block w-3 text-slate-400">{isOpen ? '▾' : '▸'}</span> {t.team}
                      </td>
                      <td className="px-4 py-2.5 text-right font-mono font-semibold text-slate-800">{fmtUsd(t.cost_usd)}</td>
                      <td className="px-4 py-2.5 text-right font-mono text-slate-600">{fmtCpt(t.cost_per_task)}</td>
                      <td className="px-4 py-2.5 text-right text-slate-500 tabular-nums">{fmtInt(t.task_count)}</td>
                      <td className="px-4 py-2.5 text-right tabular-nums text-slate-600">{t.attribution_pct}%</td>
                      <td className="px-4 py-2.5"><span className={`text-[10px] font-semibold px-1.5 py-0.5 rounded-full ${sb.cls}`}>{sb.txt}</span></td>
                    </tr>
                    {isOpen && t.features.map(f => (
                      <Fragment key={f.feature}>
                        <tr className="bg-slate-50/60 border-t border-slate-100">
                          <td className="px-4 py-1.5 pl-10 text-slate-600">{f.feature}</td>
                          <td className="px-4 py-1.5 text-right font-mono text-slate-600">{fmtUsd(f.cost_usd)}</td>
                          <td className="px-4 py-1.5 text-right font-mono text-slate-500">{fmtCpt(f.cost_per_task)}</td>
                          <td className="px-4 py-1.5 text-right text-slate-500 tabular-nums">{fmtInt(f.task_count)}</td>
                          <td className="px-4 py-1.5 text-right tabular-nums text-slate-500">{f.attribution_pct}%</td>
                          <td className="px-4 py-1.5" />
                        </tr>
                        {f.agents.map(a => (
                          <tr key={f.feature + a.agent_name} className="bg-slate-50/30 border-t border-slate-50">
                            <td className="px-4 py-1 pl-16 text-slate-400 text-[11px]">{a.agent_name}</td>
                            <td className="px-4 py-1 text-right font-mono text-slate-400">{fmtUsd(a.cost_usd)}</td>
                            <td className="px-4 py-1 text-right font-mono text-slate-400">{fmtCpt(a.cost_per_task)}</td>
                            <td className="px-4 py-1 text-right text-slate-400 tabular-nums">{fmtInt(a.task_count)}</td>
                            <td className="px-4 py-1 text-right tabular-nums text-slate-400">{a.attribution_pct}%</td>
                            <td className="px-4 py-1" />
                          </tr>
                        ))}
                      </Fragment>
                    ))}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="px-4 py-2 text-[10px] text-slate-400">Margin (cost vs. revenue) is intentionally omitted — no revenue source in this build. Planned for a future release.</p>
      </div>

      {/* Env split + Unattributable */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
          <h3 className="text-sm font-semibold text-slate-800 mb-2">Environment Split</h3>
          {data.environment_split.length === 0 ? <Empty msg="No environment tags." /> : data.environment_split.map(e => (
            <div key={e.environment} className="flex items-center gap-3 py-1">
              <span className="text-xs font-medium text-slate-600 w-24 capitalize truncate">{e.environment}</span>
              <div className="flex-1 h-2 bg-slate-100 rounded-full overflow-hidden">
                <div className="h-full bg-violet-400 rounded-full" style={{ width: `${e.pct_of_total}%` }} />
              </div>
              <span className="text-xs font-mono font-semibold text-slate-700 w-14 text-right">{fmtUsd(e.cost_usd)}</span>
              <span className="text-xs text-slate-400 w-12 text-right">{e.pct_of_total}%</span>
            </div>
          ))}
        </div>

        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-4 py-3">
            <h3 className="text-sm font-semibold text-slate-800">Unattributable Spend Ledger</h3>
            <p className="text-xs text-slate-400">{fmtUsd(data.unattributed_spend_usd)} cannot be charged back — grouped by available tags</p>
          </div>
          {data.unattributable.length === 0 ? <Empty msg="All spend is fully attributed 🎉" /> : (
            <div className="overflow-x-auto max-h-64">
              <table className="w-full text-[11px]">
                <thead>
                  <tr className="bg-slate-50 text-slate-400 text-[10px] uppercase tracking-wide">
                    <th className="text-left px-4 py-2 font-medium">Tags Present</th>
                    <th className="text-left px-4 py-2 font-medium">Tags Missing</th>
                    <th className="text-right px-4 py-2 font-medium">Calls</th>
                    <th className="text-right px-4 py-2 font-medium">Est. Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {data.unattributable.slice(0, 12).map((u, i) => (
                    <tr key={i} className="border-t border-slate-100">
                      <td className="px-4 py-2 text-slate-600">{u.tags_present.length ? u.tags_present.join(', ') : 'None'}</td>
                      <td className="px-4 py-2 text-red-500">{u.tags_missing.join(', ')}</td>
                      <td className="px-4 py-2 text-right tabular-nums text-slate-500">{fmtInt(u.call_count)}</td>
                      <td className="px-4 py-2 text-right font-mono font-semibold text-slate-700">{fmtUsd(u.est_cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Attribution trend */}
      <div className="bg-white border border-slate-200 rounded-xl px-4 py-3">
        <h3 className="text-sm font-semibold text-slate-800">Attribution Trend</h3>
        <p className="text-xs text-slate-400 mb-2">Attributed (green) vs total (dashed) spend over the selected window. Is the gap shrinking?</p>
        <AreaTrend points={(trend?.months ?? []).map(m => ({ label: m.label, attributed: m.attributed_usd, total: m.attributed_usd + m.unattributed_usd }))} />
      </div>
    </div>
  );
}

// ===========================================================================
// Tab 3 — Tag Compliance
// ===========================================================================
