'use client';

import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { CheckCircle2, Loader2 } from 'lucide-react';
import type { TierKey } from '@/lib/gateway';
import { WORKFLOW, TIER_COLOR, TIER_SHORT, type SubAgentResult, type SubAgentSpec } from '@/lib/workflow';
import { topoLevels } from '@/lib/agent-doc';
import { formatMs, formatUsd } from '@/lib/playground-format';

export type AgentCardStatus = 'idle' | 'running' | 'done';


function TierPill({ tier }: { tier: TierKey }) {
  const c = TIER_COLOR[tier];
  return (
    <span
      className="inline-flex items-center whitespace-nowrap rounded-full border px-1.5 py-0.5 text-[10px] font-semibold"
      style={{ borderColor: c.stroke, backgroundColor: c.fill, color: c.text }}
    >
      {TIER_SHORT[tier]}
    </span>
  );
}

function AgentCard({
  spec,
  status,
  result,
  isRunActive = false,
  onSelect,
  selected = false,
}: {
  spec: SubAgentSpec;
  status: AgentCardStatus;
  result?: SubAgentResult;
  isRunActive?: boolean;
  onSelect?: (id: string) => void;
  selected?: boolean;
}) {
  const isRunning = status === 'running';
  const isDone = status === 'done';
  const clickable = onSelect != null && result != null;

  return (
    <div
      role={clickable ? 'button' : undefined}
      tabIndex={clickable ? 0 : undefined}
      onClick={clickable ? () => onSelect!(spec.id) : undefined}
      onKeyDown={
        clickable
          ? (e) => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault();
                onSelect!(spec.id);
              }
            }
          : undefined
      }
      className={[
        `relative flex min-w-[152px] max-w-[180px] flex-col rounded-2xl border px-4 py-3 transition-all duration-300 ${isDone ? 'bg-blue-50' : 'bg-white'}`,
        clickable ? 'cursor-pointer hover:-translate-y-0.5 hover:shadow-md' : '',
        selected
          ? 'border-indigo-400 shadow-[0_0_0_3px_rgba(99,102,241,0.25)]'
          : isRunning
          ? 'border-indigo-300 shadow-[0_0_0_3px_rgba(99,102,241,0.18),0_4px_20px_rgba(99,102,241,0.12)]'
          : isDone
          ? 'border-blue-400'
          : 'border-slate-200',
      ].join(' ')}
    >
      {/* status indicator */}
      <div className="absolute right-3 top-3">
        {isRunning && <Loader2 size={13} className="animate-spin text-indigo-400" />}
        {isDone && <CheckCircle2 size={13} className="text-emerald-500" />}
      </div>

      {/* avatar */}
      {/* <div
        className={[
          'mb-2 flex h-9 w-9 items-center justify-center rounded-full border transition-colors duration-300',
          isRunning
            ? 'border-indigo-200 bg-indigo-50 text-indigo-600'
            : isDone
            ? 'border-slate-200 bg-slate-50 text-slate-600'
            : 'border-slate-200 bg-slate-50 text-slate-300',
        ].join(' ')}
      >
        <User size={15} />
      </div> */}

      {/* name — reserve two lines so 1- and 2-line names keep cards the same height */}
      <p className={`min-h-[2.25rem] pr-5 text-sm font-bold leading-tight transition-colors duration-300 ${status === 'idle' ? 'text-slate-400' : 'text-slate-900'}`}>{spec.label}</p>

      {/* metrics — only once done */}
      {isDone && result && (
        <div className="mt-3 min-h-[64px] space-y-1.5 border-t border-slate-100 pt-2.5">
          <TierPill tier={result.routedTo} />
          <div className="flex justify-between text-[11px]">
            <span className="text-slate-400">Cost</span>
            <span className="font-semibold text-slate-800">{formatUsd(result.costUsd)}</span>
          </div>
          <div className="flex justify-between text-[11px]">
            <span className="text-slate-400">Latency</span>
            <span className="font-semibold text-slate-800">{formatMs(result.latencyMs)}</span>
          </div>
          {result.cacheState === 'hit' && (
            <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
              ⚡ cached
            </span>
          )}
        </div>
      )}

      {/* shimmer placeholder — shown on cards that haven't finished yet while a run is in progress */}
      {!isDone && isRunActive && (
        <div className="mt-3 min-h-[64px] animate-pulse space-y-1.5 border-t border-slate-100 pt-2.5">
          <div className="h-5 w-14 rounded-full bg-slate-200" />
          <div className="flex items-center justify-between">
            <div className="h-2 w-5 rounded bg-slate-100" />
            <div className="h-2 w-10 rounded bg-slate-100" />
          </div>
          <div className="flex items-center justify-between">
            <div className="h-2 w-7 rounded bg-slate-100" />
            <div className="h-2 w-12 rounded bg-slate-100" />
          </div>
        </div>
      )}
    </div>
  );
}

function Connector({ lit }: { lit: boolean }) {
  const color = lit ? '#6366f1' : '#cbd5e1';
  return (
    <div className="flex shrink-0 items-center" style={{ height: 64 }}>
      <svg
        width="48"
        height="16"
        viewBox="0 0 48 16"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
        style={{ transition: 'all 0.4s ease' }}
      >
        {/* shaft */}
        <line
          x1="0"
          y1="8"
          x2="36"
          y2="8"
          stroke={color}
          strokeWidth="2"
          strokeLinecap="round"
          // strokeDasharray={lit ? 'none' : '5 3'}
          style={{ transition: 'stroke 0.4s ease' }}
        />
        {/* arrowhead triangle */}
        <polygon
          points="34,2 46,8 34,14"
          fill={color}
          style={{ transition: 'fill 0.4s ease' }}
        />
      </svg>
    </div>
  );
}

/**
 * Agent flow canvas with real-time active highlight.
 *
 * Without a `workflow` prop this renders the built-in claims pipeline as the
 * original horizontal 5-card chain (unchanged). With a `workflow` prop
 * (uploaded agents) it renders a layered DAG: topo levels as columns, agents
 * stacked within a level, and SVG edges drawn between dependent cards.
 */
export function WorkflowCanvas({
  resultsById,
  activeId,
  isRunActive = false,
  workflow,
  activeIds,
  onSelectAgent,
  selectedId,
}: {
  resultsById: Record<string, SubAgentResult>;
  activeId: string | null;
  isRunActive?: boolean;
  workflow?: SubAgentSpec[];
  /** Multiple concurrently-running agents (custom DAG levels run in parallel). */
  activeIds?: string[];
  /** When set, completed agent cards become clickable and open a detail view. */
  onSelectAgent?: (id: string) => void;
  selectedId?: string | null;
}) {
  if (workflow) {
    return (
      <DagCanvas
        workflow={workflow}
        resultsById={resultsById}
        activeIds={activeIds ?? (activeId ? [activeId] : [])}
        isRunActive={isRunActive}
        onSelectAgent={onSelectAgent}
        selectedId={selectedId ?? null}
      />
    );
  }
  return (
    <div className="flex flex-nowrap items-center gap-0 overflow-x-auto pb-2">
      {WORKFLOW.map((spec, index) => {
        const result = resultsById[spec.id];
        const status: AgentCardStatus =
          result != null ? 'done' : spec.id === activeId ? 'running' : 'idle';

        const isLast = index === WORKFLOW.length - 1;
        const nextActive = !isLast && (WORKFLOW[index + 1].id === activeId || resultsById[WORKFLOW[index + 1].id] != null);
        const connectorLit = result != null && nextActive;

        return (
          <div key={spec.id} className="flex items-center">
            <AgentCard
              spec={spec}
              status={status}
              result={result}
              isRunActive={isRunActive}
              onSelect={onSelectAgent}
              selected={selectedId === spec.id}
            />
            {!isLast && <Connector lit={connectorLit} />}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Layered DAG canvas (uploaded workflows)
// ---------------------------------------------------------------------------

interface DagEdge {
  key: string;
  x1: number;
  y1: number;
  x2: number;
  y2: number;
  lit: boolean;
  /** True when the edge spans ≥2 levels and must route around intermediate cards. */
  skip: boolean;
  /** Y of the horizontal routing lane below all cards (skip edges only). */
  laneY: number;
}

function DagCanvas({
  workflow,
  resultsById,
  activeIds,
  isRunActive,
  onSelectAgent,
  selectedId,
}: {
  workflow: SubAgentSpec[];
  resultsById: Record<string, SubAgentResult>;
  activeIds: string[];
  isRunActive: boolean;
  onSelectAgent?: (id: string) => void;
  selectedId?: string | null;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState<DagEdge[]>([]);
  const [laneCount, setLaneCount] = useState(0);

  const levels = topoLevels(workflow) ?? [workflow];
  const activeKey = activeIds.join(',');

  const measure = useCallback(() => {
    const el = containerRef.current;
    if (!el) return;
    const base = el.getBoundingClientRect();
    const active = new Set(activeIds);

    // Level index per agent — an edge spanning ≥2 levels crosses an intermediate
    // column and must be routed around those cards, not straight under them.
    const levelOf = new Map<string, number>();
    const lvls = topoLevels(workflow) ?? [workflow];
    lvls.forEach((level, li) => level.forEach((s) => levelOf.set(s.id, li)));

    const rects = new Map<string, DOMRect>();
    let maxBottom = 0;
    el.querySelectorAll<HTMLElement>('[data-agent-id]').forEach((node) => {
      const id = node.dataset.agentId;
      if (!id) return;
      const r = node.getBoundingClientRect();
      rects.set(id, r);
      maxBottom = Math.max(maxBottom, r.bottom - base.top + el.scrollTop);
    });

    let skipLane = 0;
    const next: DagEdge[] = [];
    for (const spec of workflow) {
      for (const dep of spec.dependsOn) {
        const from = rects.get(dep);
        const to = rects.get(spec.id);
        if (!from || !to) continue;
        const levelDiff = (levelOf.get(spec.id) ?? 0) - (levelOf.get(dep) ?? 0);
        const skip = levelDiff >= 2;
        const laneY = skip ? maxBottom + 22 + skipLane * 16 : 0;
        if (skip) skipLane += 1;
        next.push({
          key: `${dep}->${spec.id}`,
          x1: from.right - base.left + el.scrollLeft,
          y1: from.top + from.height / 2 - base.top + el.scrollTop,
          x2: to.left - base.left + el.scrollLeft,
          y2: to.top + to.height / 2 - base.top + el.scrollTop,
          lit:
            resultsById[dep] != null &&
            (active.has(spec.id) || resultsById[spec.id] != null),
          skip,
          laneY,
        });
      }
    }
    setEdges(next);
    setLaneCount(skipLane);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workflow, resultsById, activeKey]);

  useLayoutEffect(() => {
    measure();
  }, [measure]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => measure());
    ro.observe(el);
    return () => ro.disconnect();
  }, [measure]);

  return (
    <div
      ref={containerRef}
      className="relative overflow-x-auto pb-2"
      style={laneCount > 0 ? { paddingBottom: laneCount * 16 + 28 } : undefined}
    >
      {/* edge overlay */}
      <svg className="pointer-events-none absolute inset-0 h-full w-full" fill="none">
        {edges.map((e) => {
          const color = e.lit ? '#6366f1' : '#cbd5e1';
          const dash = 'none';
          // Arrowhead points right, into the target card's left edge.
          const ax = e.x2 - 2;
          const ay = e.y2;

          // Adjacent-level edges travel through the empty gutter between two
          // columns — a smooth S-curve can never cross a card. Skip-level edges
          // would pass under intermediate cards, so route them orthogonally
          // down into a lane below all cards, across, and back up.
          let d: string;
          if (!e.skip) {
            const midX = (e.x1 + e.x2) / 2;
            d = `M ${e.x1} ${e.y1} C ${midX} ${e.y1}, ${midX} ${e.y2}, ${e.x2 - 8} ${e.y2}`;
          } else {
            const r = 10;
            const dropX = e.x1 + 24; // gutter just right of the source column
            const riseX = e.x2 - 26; // gutter just left of the target column
            const lane = e.laneY;
            d = [
              `M ${e.x1} ${e.y1}`,
              `L ${dropX - r} ${e.y1}`,
              `Q ${dropX} ${e.y1} ${dropX} ${e.y1 + r}`,
              `L ${dropX} ${lane - r}`,
              `Q ${dropX} ${lane} ${dropX + r} ${lane}`,
              `L ${riseX - r} ${lane}`,
              `Q ${riseX} ${lane} ${riseX} ${lane - r}`,
              `L ${riseX} ${e.y2 + r}`,
              `Q ${riseX} ${e.y2} ${riseX + r} ${e.y2}`,
              `L ${e.x2 - 8} ${e.y2}`,
            ].join(' ');
          }

          return (
            <g key={e.key} style={{ transition: 'all 0.4s ease' }}>
              <path
                d={d}
                stroke={color}
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeDasharray={dash}
              />
              <polygon
                points={`${ax - 9},${ay - 5} ${ax},${ay} ${ax - 9},${ay + 5}`}
                fill={color}
              />
            </g>
          );
        })}
      </svg>

      {/* level columns */}
      <div className="relative flex flex-nowrap items-center gap-12">
        {levels.map((level, li) => (
          <div key={li} className="flex shrink-0 flex-col justify-center gap-4">
            {level.map((spec) => {
              const result = resultsById[spec.id];
              const status: AgentCardStatus =
                result != null ? 'done' : activeIds.includes(spec.id) ? 'running' : 'idle';
              return (
                <div key={spec.id} data-agent-id={spec.id}>
                  <AgentCard
                    spec={spec}
                    status={status}
                    result={result}
                    isRunActive={isRunActive}
                    onSelect={onSelectAgent}
                    selected={selectedId === spec.id}
                  />
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}

export default WorkflowCanvas;
