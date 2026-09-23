'use client';
 
import { useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import { BarChart2, Tag, AlertOctagon, Zap, Bot, Settings, FlaskConical, PanelLeft } from 'lucide-react';
import { ProjectProvider } from '../../lib/ProjectContext';
import UserMenu from '../../components/layout/UserMenu';
 
const SCREENS = [
  { id: 1, path: '/overview', label: 'Overview', short: 'Overview', icon: BarChart2 },
  { id: 2, path: '/attribution', label: 'Attribution', short: 'Attr.', icon: Tag },
  { id: 3, path: '/tail-risk', label: 'Tail Risk', short: 'Risk', icon: AlertOctagon },
  { id: 4, path: '/optimize', label: 'Optimize', short: 'Optimize', icon: Zap },
  { id: 5, path: '/playground', label: 'Playground', short: 'Play', icon: FlaskConical },
  // { id: 6, path: '/governance', label: 'Governance', short: 'Gov.', icon: ShieldCheck },
  { id: 7, path: '/agents', label: 'Agents', short: 'Agents', icon: Bot },
  { id: 8, path: '/settings', label: 'Settings', short: 'Settings', icon: Settings },
];
 
const NAV_GROUPS = [
  { label: 'Monitor', ids: [1, 2, 3] },
  { label: 'Optimize', ids: [4, 5] },
  // { label: 'Improve', ids: [6] },
  { label: 'Agents', ids: [7] },
];

const SETTINGS_SCREEN = SCREENS.find(s => s.id === 8)!;
 
export default function DemoShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [expanded, setExpanded] = useState(true);

  const renderNavItem = (screen: typeof SCREENS[number]) => {
    const Icon = screen.icon;
    const isActive = pathname === screen.path || pathname.startsWith(screen.path + '/');
    return (
      <Link
        key={screen.id}
        href={screen.path}
        className={`
          relative text-sm font-medium transition-colors block
          ${expanded
            ? `mx-2 rounded-lg flex items-center gap-3 px-3 py-2 ${
                isActive
                  ? 'bg-white shadow-sm ring-1 ring-slate-200 text-slate-900'
                  : 'text-slate-500 hover:bg-slate-100 hover:text-slate-700'
              }`
            : `flex flex-col items-center justify-center gap-0.5 px-1 py-4 ${
                isActive
                  ? 'bg-blue-50 text-blue-600'
                  : 'text-slate-500 hover:bg-slate-50 hover:text-slate-700'
              }`
          }
        `}
        aria-current={isActive ? 'page' : undefined}
      >
        {!expanded && isActive && (
          <span className="absolute left-0 top-1/2 -translate-y-1/2 w-0.5 h-6 bg-blue-600 rounded-r" />
        )}
        <Icon size={16} className={`flex-shrink-0 ${isActive ? (expanded ? 'text-slate-900' : 'text-blue-600') : 'text-slate-400'}`} />
        {!expanded && (
          <span className={`text-[8px] leading-none font-medium ${isActive ? 'text-blue-500' : 'text-slate-400'}`}>
            {screen.short}
          </span>
        )}
        {expanded && <span className="whitespace-nowrap">{screen.label}</span>}
      </Link>
    );
  };

  return (
    <ProjectProvider>
      <div className="min-h-screen bg-slate-50 text-slate-800">
        <header className="fixed top-0 left-0 right-0 z-30 h-14 bg-white border-b border-slate-200 flex items-center justify-between px-4">
          <Link
            href="/overview"
            aria-label="AMS Agent Economics"
            className="flex-shrink-0 flex items-center gap-2"
          >
            <span className="flex h-7 items-center rounded-md bg-blue-600 px-2 text-sm font-extrabold tracking-tight text-white">
              AMS
            </span>
            <span className="text-sm font-semibold text-slate-700 whitespace-nowrap">
              Agent Economics
            </span>
          </Link>
          <div className="flex items-center gap-3 flex-shrink-0">
            <div className="h-5 w-px bg-slate-200" />
            <UserMenu />
          </div>
        </header>

        <aside
          className={`
          fixed left-0 top-14 bottom-0 z-20
          bg-white border-r border-slate-200
          flex flex-col overflow-hidden
          transition-[width] duration-200 ease-in-out
          ${expanded ? 'w-52' : 'w-14'}
        `}
        >
          <div className={`flex items-center h-10 flex-shrink-0 ${expanded ? 'justify-end px-2' : 'justify-center'}`}>
            <button
              type="button"
              onClick={() => setExpanded(v => !v)}
              aria-label={expanded ? 'Collapse sidebar' : 'Expand sidebar'}
              aria-expanded={expanded}
              className="p-1.5 rounded-md text-slate-400 hover:bg-slate-100 hover:text-slate-600 transition-colors"
            >
              <PanelLeft size={16} />
            </button>
          </div>

          <nav className="flex-1 overflow-y-auto py-1">
            {NAV_GROUPS.map((group, gi) => {
              const items = SCREENS.filter(s => group.ids.includes(s.id));
              return (
                <div key={group.label} className={gi > 0 ? (expanded ? 'mt-4' : '') : ''}>
                  <div
                    className={`
                    px-4 mb-1 flex items-center overflow-hidden
                    transition-all duration-150
                    ${expanded ? 'opacity-100 h-5' : 'opacity-0 h-0 mb-0'}
                  `}
                  >
                    <span className="text-[10px] font-bold text-slate-400 uppercase tracking-wider whitespace-nowrap">
                      {group.label}
                    </span>
                  </div>
                  <div className="space-y-0.5">
                    {items.map(renderNavItem)}
                  </div>
                </div>
              );
            })}
          </nav>

          <div className="flex-shrink-0 border-t border-slate-200 pt-2 pb-8">
            {renderNavItem(SETTINGS_SCREEN)}
          </div>
        </aside>

        <main className={`${expanded ? 'ml-52' : 'ml-14'} pt-14 min-h-screen flex flex-col transition-[margin] duration-200`}>
          <div className="flex-1 px-6 py-5">{children}</div>
          <footer className="border-t border-slate-200 bg-white px-6 py-2.5 mt-auto">
            <div className="flex items-center justify-between">
              <p className="text-xs text-slate-400"></p>
              <p className="text-xs text-slate-400"> </p>
            </div>
          </footer>
        </main>
      </div>
    </ProjectProvider>
  );
}