'use client';

/**
 * Project / time-window selector bar.
 */
import { ProjectSelect } from '../../../components/shared/ProjectSelect';
import { SegmentedControl, Toolbar } from '../../../components/ui/Toolbar';
import { type TimeWindow as TW } from '../../../lib/time';

export function DataBar({ project, projects, timeWindow, setProject, setTimeWindow, isLoading }: {
  project: string; projects: string[]; timeWindow: TW;
  setProject: (p: string) => void; setTimeWindow: (w: TW) => void; isLoading: boolean;
}) {
  const windows = ['24h', '7d', '30d', '90d'] as const;
  return (
    <Toolbar>
      <ProjectSelect value={project} onChange={setProject} projects={projects} />
      <SegmentedControl
        value={timeWindow}
        options={windows}
        onChange={(w) => setTimeWindow(w as TW)}
      />
      <span className="ml-auto text-xs text-graphite-400 flex items-center gap-1.5 min-h-[1.25rem]">
        {isLoading ? 'Loading…' : ''}
      </span>
    </Toolbar>
  );
}
