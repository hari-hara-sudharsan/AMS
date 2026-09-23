'use client';

/**
 * Project / time-window selector bar.
 */
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { type TimeWindow as TW } from '../../../lib/time';

export function DataBar({ project, projects, timeWindow, setProject, setTimeWindow, isLoading }: {
  project: string; projects: string[]; timeWindow: TW;
  setProject: (p: string) => void; setTimeWindow: (w: TW) => void; isLoading: boolean;
}) {
  return (
    <div className="bg-white border border-slate-200 rounded-xl px-4 py-2.5 flex items-center gap-3 flex-wrap">
      <div className="flex items-center gap-2">
        <span className="text-xs text-slate-500 font-medium">Project</span>
        <ProjectSelect value={project} onChange={setProject} projects={projects} />
      </div>
      <div className="flex items-center gap-0.5 bg-slate-100 rounded-lg p-0.5">
        {(['24h', '7d', '30d', '90d'] as TW[]).map(wv => (
          <button key={wv} onClick={() => setTimeWindow(wv)}
            className={`px-2.5 py-1 rounded-md text-xs font-medium transition-colors ${timeWindow === wv ? 'bg-white text-slate-800 shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}>
            {wv}
          </button>
        ))}
      </div>
      <span className="ml-auto text-xs text-slate-400 flex items-center gap-1.5">
        {isLoading ? 'Loading…' : ''}
      </span>
    </div>
  );
}
