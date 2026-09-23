import DemoShell from './DemoShell';

// These pages are browser-driven dashboards; forcing dynamic rendering avoids
// expensive static prerender retries during CI/local builds when APIs are not reachable.
export const dynamic = 'force-dynamic';
export const revalidate = 0;

export default function DemoLayout({ children }: { children: React.ReactNode }) {
  return <DemoShell>{children}</DemoShell>;
}
