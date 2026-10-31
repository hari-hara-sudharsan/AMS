/** Route labels for shell chrome — keep in sync with app/(demo) routes. */
export const ROUTE_TITLES: Record<string, string> = {
  '/overview': 'Overview',
  '/attribution': 'Attribution',
  '/tail-risk': 'Tail Risk',
  '/optimize': 'Optimize',
  '/scores': 'Eval Scores',
  '/playground': 'Playground',
  '/agents': 'Agents',
  '/settings': 'Settings',
  '/governance': 'Governance',
}

export function titleForPath(pathname: string): string {
  if (ROUTE_TITLES[pathname]) return ROUTE_TITLES[pathname]
  for (const [path, title] of Object.entries(ROUTE_TITLES)) {
    if (pathname.startsWith(path + '/')) return title
  }
  return 'AMS'
}
