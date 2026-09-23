/**
 * Bounded-concurrency map used by the all-projects fan-out.
 */

// ────────────────────────────────────────────────────────────
// pooledMap utility (all-projects fan-out)
// ────────────────────────────────────────────────────────────
export async function pooledMap<T, R>(
  items: T[],
  fn: (item: T) => Promise<R>,
  limit: number,
): Promise<R[]> {
  const results: R[] = new Array(items.length)
  let idx = 0
  async function worker() {
    while (idx < items.length) {
      const i = idx++
      results[i] = await fn(items[i])
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker))
  return results
}

// Frontier share below this is healthy; between this and FRONTIER_WARN_PCT is
