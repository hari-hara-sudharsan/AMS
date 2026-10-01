'use client';

import { useEffect, useState } from 'react';
import Link from 'next/link';
import { usePathname } from 'next/navigation';
import {
  BarChart2,
  Tag,
  AlertOctagon,
  Zap,
  Bot,
  Settings,
  Shield,
  FlaskConical,
  Menu,
  X,
  type LucideIcon,
} from 'lucide-react';
import { ProjectProvider } from '../../lib/ProjectContext';
import UserMenu from '../../components/layout/UserMenu';
import { titleForPath } from '../../lib/nav';
import { isAmsPreviewMode } from '../../lib/demo/mode';
import { PreviewPortfolioProvider } from '../../lib/demo/PreviewPortfolioProvider';
import { PreviewWorkspaceBanner } from '../../components/preview/PreviewWorkspaceBanner';
import { WorkspaceToastHost } from '../../components/preview/WorkspaceToastHost';

type NavItem = {
  path: string;
  label: string;
  icon: LucideIcon;
};

const OVERVIEW: NavItem = { path: '/overview', label: 'Overview', icon: BarChart2 };

const NAV_GROUPS: { label: string; items: NavItem[] }[] = [
  {
    label: 'Intelligence',
    items: [
      { path: '/attribution', label: 'Attribution', icon: Tag },
      { path: '/tail-risk', label: 'Tail Risk', icon: AlertOctagon },
      { path: '/optimize', label: 'Optimize', icon: Zap },
    ],
  },
  {
    label: 'Operations',
    items: [
      { path: '/agents', label: 'Agents', icon: Bot },
      { path: '/playground', label: 'Playground', icon: FlaskConical },
    ],
  },
];

const SYSTEM_NAV: NavItem[] = [
  { path: '/governance', label: 'Governance', icon: Shield },
  { path: '/settings', label: 'Settings', icon: Settings },
];

function NavLink({
  item,
  isActive,
  onNavigate,
}: {
  item: NavItem;
  isActive: boolean;
  onNavigate?: () => void;
}) {
  const Icon = item.icon;
  return (
    <Link
      href={item.path}
      onClick={onNavigate}
      className={[
        'group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium transition-all duration-200',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/35',
        isActive
          ? 'bg-graphite-950 text-white shadow-ams-sm'
          : 'text-graphite-600 hover:bg-canvas-100 hover:text-graphite-900',
      ].join(' ')}
      aria-current={isActive ? 'page' : undefined}
    >
      <Icon
        size={18}
        strokeWidth={1.75}
        className={isActive ? 'text-white/90' : 'text-graphite-400 group-hover:text-graphite-600'}
        aria-hidden
      />
      <span>{item.label}</span>
    </Link>
  );
}

export default function DemoShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const [mobileOpen, setMobileOpen] = useState(false);
  const pageTitle = titleForPath(pathname);

  useEffect(() => {
    setMobileOpen(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setMobileOpen(false);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [mobileOpen]);

  useEffect(() => {
    document.body.style.overflow = mobileOpen ? 'hidden' : '';
    return () => {
      document.body.style.overflow = '';
    };
  }, [mobileOpen]);

  const isActive = (path: string) =>
    pathname === path || pathname.startsWith(path + '/');

  const sidebar = (
    <div className="flex h-full flex-col">
      <div className="flex h-14 items-center gap-2.5 px-4 border-b border-graphite-200/60 lg:h-auto lg:border-0 lg:px-3 lg:pt-6 lg:pb-4">
        <Link
          href="/overview"
          className="flex items-center gap-2.5 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-accent-500/35"
          aria-label="AMS home"
        >
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-graphite-950 text-xs font-bold tracking-tight text-white">
            AMS
          </span>
          <span className="hidden lg:block text-sm font-semibold text-graphite-900 leading-tight">
            Agent Economics
          </span>
        </Link>
        <button
          type="button"
          className="ml-auto lg:hidden p-2 rounded-lg text-graphite-500 hover:bg-canvas-100"
          aria-label="Close menu"
          onClick={() => setMobileOpen(false)}
        >
          <X size={20} />
        </button>
      </div>

      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-6" aria-label="Main">
        <div>
          <NavLink item={OVERVIEW} isActive={isActive(OVERVIEW.path)} onNavigate={() => setMobileOpen(false)} />
        </div>

        {NAV_GROUPS.map((group) => (
          <div key={group.label}>
            <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-graphite-400">
              {group.label}
            </p>
            <div className="space-y-0.5">
              {group.items.map((item) => (
                <NavLink
                  key={item.path}
                  item={item}
                  isActive={isActive(item.path)}
                  onNavigate={() => setMobileOpen(false)}
                />
              ))}
            </div>
          </div>
        ))}
      </nav>

      <div className="border-t border-graphite-200/60 p-3 pb-6">
        <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.14em] text-graphite-400">
          System
        </p>
        {SYSTEM_NAV.map((item) => (
          <NavLink
            key={item.path}
            item={item}
            isActive={isActive(item.path)}
            onNavigate={() => setMobileOpen(false)}
          />
        ))}
      </div>
    </div>
  );

  const previewMode = isAmsPreviewMode();

  return (
    <PreviewPortfolioProvider>
    <ProjectProvider>
      <div className="min-h-screen bg-canvas-50 text-graphite-900">
        {previewMode && <PreviewWorkspaceBanner />}
        {previewMode && <WorkspaceToastHost />}
        {/* Mobile backdrop */}
        {mobileOpen && (
          <button
            type="button"
            className="fixed inset-0 z-40 bg-graphite-950/20 backdrop-blur-sm lg:hidden"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          />
        )}

        {/* Sidebar */}
        <aside
          className={[
            'fixed left-0 top-0 z-50 h-full w-[min(280px,88vw)] bg-white/95 backdrop-blur-xl border-r border-graphite-200/70 shadow-ams-md',
            'transition-transform duration-300 ease-out lg:translate-x-0 lg:w-60 lg:shadow-none',
            mobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0',
          ].join(' ')}
        >
          {sidebar}
        </aside>

        {/* Main column */}
        <div className="lg:pl-60 flex min-h-screen flex-col">
          <header
            className="sticky top-0 z-30 flex h-14 items-center gap-3 border-b border-graphite-200/60 bg-canvas-50/80 backdrop-blur-xl px-4 md:px-6 lg:px-8"
          >
            <button
              type="button"
              className="lg:hidden p-2 -ml-1 rounded-lg text-graphite-600 hover:bg-white ams-focus-ring"
              aria-label="Open menu"
              aria-expanded={mobileOpen}
              onClick={() => setMobileOpen(true)}
            >
              <Menu size={20} />
            </button>
            <div className="min-w-0 flex-1">
              <p className="text-[11px] font-medium uppercase tracking-[0.12em] text-graphite-400 hidden sm:block">
                AMS
              </p>
              <h1 className="text-sm md:text-base font-semibold text-graphite-900 truncate tracking-tight">
                {pageTitle}
              </h1>
            </div>
            <UserMenu />
          </header>

          <main className="flex-1 px-4 py-6 md:px-6 md:py-8 lg:px-8">
            <div className="ams-page">{children}</div>
          </main>
        </div>
      </div>
    </ProjectProvider>
    </PreviewPortfolioProvider>
  );
}
