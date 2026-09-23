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
import { Surface } from '@/components/ui/Surface';
import { SectionHeader } from '@/components/ui/SectionHeader';
import { StatusBadge } from '@/components/ui/StatusBadge';

export function ComplianceTab({ data, gate, loading, onFixAgent }: {
  data: ComplianceResponse | null;
  gate: AgentGateResponse | null;
  loading: boolean;
  onFixAgent: (agent: AgentGateItem) => void;
}) {
  if (loading) return <Loading />;
  if (!data) return <Empty msg="No compliance data for this project and window." />;

  const covColor = (p: number) => (p >= 95 ? 'text-success-700' : p >= 85 ? 'text-warning-600' : 'text-danger-600');
  const dims = data.dimensions;
  const trendDates = data.trend.map(t => t.date);
  const trendSeries = DIM_ORDER.map(d => ({
    name: DIM_LABELS[d],
    values: data.trend.map(t => t.coverage[d] ?? 0),
  }));

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-3 gap-4">
        {dims.map(d => {
          const delta = d.delta_pp;
          return (
            <Surface key={d.dimension} padding="sm">
              <div className="flex items-center justify-between gap-2 mb-2">
                <span className="text-caption font-semibold text-graphite-600">
                  {DIM_LABELS[d.dimension as BreakdownDimension] ?? d.dimension}
                </span>
                {delta !== null && delta !== undefined && (
                  <span className={`text-caption font-semibold tabular-nums ${delta >= 0 ? 'text-success-700' : 'text-danger-600'}`}>
                    {delta >= 0 ? '▲' : '▼'} {Math.abs(delta).toFixed(1)}pp
                  </span>
                )}
              </div>
              <p className={`text-metric tabular-nums tracking-tight ${covColor(d.coverage_pct)}`}>{d.coverage_pct}%</p>
              <p className="text-caption text-graphite-500 mt-1.5">
                Miss {d.miss_pct}% · {fmtUsd(d.dollar_impact_usd)} at risk
              </p>
            </Surface>
          );
        })}
      </div>

      <Surface padding="sm">
        <SectionHeader
          title="Tag coverage trend"
          description="All tags across the selected window. A sudden step down often means new non-compliant agents."
          className="mb-3"
        />
        <MultiLineTrend dates={trendDates} series={trendSeries} />
        <div className="flex flex-wrap gap-3 mt-3">
          {trendSeries.map((s, i) => (
            <span key={s.name} className="flex items-center gap-1.5 text-caption text-graphite-500">
              <span className="w-2 h-2 rounded-full" style={{ background: TREND_COLORS[i % TREND_COLORS.length] }} aria-hidden />
              {s.name}
            </span>
          ))}
        </div>
      </Surface>

      <Surface padding="none" className="overflow-hidden">
        <div className="px-5 pt-5 pb-3">
          <SectionHeader
            title="Agent compliance gate"
            description={
              gate
                ? `${gate.non_compliant} of ${gate.total} agents shipped without full tag coverage.`
                : 'Agents and their tag compliance.'
            }
            className="mb-0"
          />
        </div>
        {!gate ? (
          <Loading />
        ) : gate.agents.length === 0 ? (
          <Empty msg="No agents observed in this window." />
        ) : (
          <ul className="divide-y divide-graphite-100/90">
            {gate.agents.map(a => (
              <li
                key={a.agent_name}
                className="px-5 py-3 flex flex-col sm:flex-row sm:items-center gap-3 hover:bg-canvas-50/60 transition-colors duration-150"
              >
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-body-sm font-semibold text-graphite-900 truncate">{a.agent_name}</span>
                    {a.team && <span className="text-caption text-graphite-400">· {a.team}</span>}
                  </div>
                  {a.compliant ? (
                    <span className="text-caption text-success-700">Compliant</span>
                  ) : (
                    <span className="text-caption text-danger-600 break-words">
                      Missing tags: {a.missing_tags.join(', ')}
                    </span>
                  )}
                </div>
                <span className="text-body-sm tabular-nums text-graphite-600 shrink-0">{fmtUsd(a.cost_usd)}</span>
                <button
                  type="button"
                  onClick={() => onFixAgent(a)}
                  className="rounded-xl p-2 text-graphite-400 transition-colors hover:bg-canvas-100 hover:text-accent-600 ams-focus-ring shrink-0"
                  aria-label={`Edit tags for ${a.agent_name}`}
                >
                  <Pencil size={14} strokeWidth={1.75} />
                </button>
                {a.compliant ? (
                  <StatusBadge tone="success">OK</StatusBadge>
                ) : (
                  <StatusBadge tone="danger">Fix</StatusBadge>
                )}
              </li>
            ))}
          </ul>
        )}
      </Surface>
    </div>
  );
}
