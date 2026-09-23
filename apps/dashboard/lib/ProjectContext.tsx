'use client';

import { createContext, useContext, useEffect, useState } from 'react';
import { isAmsPreviewMode } from './demo/mode';
import { getPreviewProjectsResponse, subscribePreviewState } from './demo/store';

const STORAGE_KEY = 'aep_selected_project';

interface ProjectContextValue {
  project: string;
  projects: string[];
  projectMap: Record<string, string>;
  hydrated: boolean;
  setProject: (p: string) => void;
}

const ProjectContext = createContext<ProjectContextValue>({
  project: '',
  projects: [],
  projectMap: {},
  hydrated: false,
  setProject: () => {},
});

export function ProjectProvider({ children }: { children: React.ReactNode }) {
  const [projects, setProjects] = useState<string[]>([]);
  const [projectMap, setProjectMap] = useState<Record<string, string>>({});
  const [hydrated, setHydrated] = useState(false);
  // Always start with '' on both server and client to avoid hydration mismatch.
  // localStorage is read in a useEffect after hydration completes.
  const [project, setProjectState] = useState<string>('');

  useEffect(() => {
    const saved = localStorage.getItem(STORAGE_KEY) ?? '';
    if (saved) setProjectState(saved);
    setHydrated(true);
  }, []);

  useEffect(() => {
    const load = () => {
      if (isAmsPreviewMode()) {
        const data = getPreviewProjectsResponse();
        setProjects(data.projects);
        setProjectMap(data.projectMap);
        return;
      }
      fetch('/api/metrics/projects')
        .then(r => r.json())
        .then((data: { projects?: string[]; projectMap?: Record<string, string> }) => {
          const projs = data.projects ?? [];
          setProjects(projs);
          setProjectMap(data.projectMap ?? {});
        })
        .catch(() => {});
    };
    load();
    if (!isAmsPreviewMode()) return;
    return subscribePreviewState(load);
  }, []);

  const setProject = (p: string) => {
    setProjectState(p);
    localStorage.setItem(STORAGE_KEY, p);
  };

  return (
    <ProjectContext.Provider value={{ project, projects, projectMap, hydrated, setProject }}>
      {children}
    </ProjectContext.Provider>
  );
}

export function useProject() {
  return useContext(ProjectContext);
}
