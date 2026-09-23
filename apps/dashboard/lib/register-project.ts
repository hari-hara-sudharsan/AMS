/**
 * Server-only constants for playground workflow attribution.
 *
 * Playground runs (the built-in demo AND uploaded "Upload your agent" workflows)
 * are DELIBERATELY excluded from the real project registry and from platform
 * metrics/attribution — they are a sandbox, not customer traffic. Two mechanisms
 * enforce this:
 *   1. We do NOT register the playground project (no POST /projects/upsert), so it
 *      never appears in the control-plane projects table / dashboard picker.
 *   2. Every playground gateway call carries the reserved PLAYGROUND_MARKER_TAG,
 *      which the economics ingestion (`normalize_spend_row`) uses to skip the row
 *      so it never enters `llm_call_facts` — excluding it from all read-model
 *      metrics regardless of the ae.project/environment the run is tagged with.
 */

/** ae.project tag value for the built-in playground workflow calls. */
export const PLAYGROUND_PROJECT_KEY = 'claims-processing';

/**
 * All project keys that are Playground/sandbox traffic and must be hidden from
 * the project picker + attribution. Includes the built-in workflow plus known
 * uploaded ("Upload your agent") workflows that predate the ae.playground marker
 * (their historical spend rows carry a real-looking project tag but the
 * playground-only usecase signature). Kept in sync with the economics denylist
 * services/economics/read_model.py::EXCLUDED_PROJECT_KEYS.
 */
export const PLAYGROUND_EXCLUDED_PROJECT_KEYS: ReadonlySet<string> = new Set([
  PLAYGROUND_PROJECT_KEY,
  'bfs-loan-origination',
  'abi',
]);

/**
 * Reserved marker appended to EVERY playground gateway call (non-overridable).
 * Its presence is the single, authoritative signal that a spend-log row is
 * playground/sandbox traffic. Survives the economics `ae.*` metadata filter
 * (SAFE_METADATA_PREFIXES) because it is an `ae.` tag. Keep in sync with the
 * exclusion in services/economics/read_model.py::normalize_spend_row.
 */
export const PLAYGROUND_MARKER_TAG = 'ae.playground:1';
