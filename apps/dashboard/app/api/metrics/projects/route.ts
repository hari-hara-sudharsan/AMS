// Project list = registered projects only (control-plane read-model). A project
// becomes registered when it calls ae.init(), which fires a best-effort
// POST /projects/upsert into the control-plane projects table. This is
// framework-agnostic — every SDK agent architecture (OpenAI, ADK, LangChain,
// LangGraph) goes through the same ae.init() entry point, so they all
// self-register uniformly.
//
// We deliberately do NOT union in Langfuse live-traffic keys: a project should
// only appear once it has been explicitly registered through the SDK, not
// because a stray tagged trace showed up. Falls back to KNOWN_PROJECTS if the
// control plane is unreachable so the picker is never empty on a fresh deploy.
import { PLAYGROUND_EXCLUDED_PROJECT_KEYS } from '@/lib/register-project'
import { isSampleWorkspaceEnvEnabled } from '@/lib/demo/sampleWorkspace'
import { sampleProjectsResponse } from '@/lib/demo/serverResponses'

export async function GET() {
  if (isSampleWorkspaceEnvEnabled()) {
    return Response.json(sampleProjectsResponse())
  }
  const cpBase = process.env.CONTROL_PLANE_URL ?? 'http://localhost:8003'

  const features = (process.env.KNOWN_FEATURES ?? '')
    .split(',')
    .map(s => s.trim())
    .filter(Boolean)

  // Registered projects (gives id→key map + display names).
  const projectMap: Record<string, string> = {}

  const registeredRows = await fetch(`${cpBase}/projects`, { cache: 'no-store' })
    .then(r => (r.ok ? r.json() as Promise<{ id: string; key: string; name: string }[]> : []))
    .catch(err => { console.error('[api/metrics/projects] control-plane /projects failed:', err); return [] })

  const seen = new Set<string>()
  const projects: string[] = []
  for (const r of registeredRows) {
    // Exclude Playground/sandbox projects — not customer traffic, must never
    // appear in the picker/attribution. Defensive: prod may still hold rows
    // from before registration was removed.
    if (PLAYGROUND_EXCLUDED_PROJECT_KEYS.has(r.key)) continue
    projectMap[r.id] = r.key
    if (r.key && !seen.has(r.key)) {
      seen.add(r.key)
      projects.push(r.key)
    }
  }

  // Fallback: if the control plane returned no project (e.g. a fresh deployment
  // before the first agent has run ae.init()), seed the picker from
  // KNOWN_PROJECTS so the dashboard is usable instead of showing an empty selector.
  if (projects.length === 0) {
    for (const k of (process.env.KNOWN_PROJECTS ?? '')
      .split(',')
      .map(s => s.trim())
      .filter(Boolean)) {
      if (!seen.has(k)) {
        seen.add(k)
        projects.push(k)
      }
    }
  }

  return Response.json({ projects, projectMap, features })
}
