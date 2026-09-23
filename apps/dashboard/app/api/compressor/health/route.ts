export async function GET() {
  const base = process.env.COMPRESSOR_URL ?? 'http://localhost:8004'
  try {
    const resp = await fetch(`${base}/health`, { cache: 'no-store' })
    const text = await resp.text()
    const body = text.trim() ? JSON.parse(text) : { status: 'unknown' }
    return Response.json(body, { status: resp.status })
  } catch {
    return Response.json(
      { status: 'unreachable', llmlingua2_loaded: false, llm_fallback_ready: false, active_engine: 'none' },
      { status: 200 }
    )
  }
}
