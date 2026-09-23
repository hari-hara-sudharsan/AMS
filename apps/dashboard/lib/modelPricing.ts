/**
 * Model pricing — behavior lives here, the rate card does not.
 *
 * The static table is authored once in
 * packages/ae-contracts/ae_contracts/pricing.py and rendered into
 * lib/generated/modelPricing.generated.ts by `python scripts/sync_contracts.py`
 * (ADR-0010). CI runs `sync_contracts.py --check`, so a stale generated table
 * fails the build instead of silently disagreeing with the Action-Item Engine.
 * This replaced scripts/check_pricing_parity.py.
 *
 * The static table is the FALLBACK only: hydrateModelPricing() merges live
 * per-1M prices from the gateway's /model/info (via /api/models → AIE
 * /models/registry) on top, so customer deployments with different models get
 * correct pricing without regenerating anything.
 *
 * To add or reprice a model, edit the rate card and regenerate. Do not edit
 * lib/generated/modelPricing.generated.ts.
 */
export { MODEL_PRICING, BATCH_API_DISCOUNT } from './generated/modelPricing.generated';
export type { ModelPricing } from './generated/modelPricing.generated';

import { MODEL_PRICING } from './generated/modelPricing.generated';
import type { ModelPricing } from './generated/modelPricing.generated';


/** Resolve a pricing entry, tolerating provider prefixes ("azure/gpt-5.6-sol" → "gpt-5.6-sol"). */
function pricingEntry(model: string | null | undefined): ModelPricing | null {
  if (!model) return null;
  return MODEL_PRICING[model] ?? MODEL_PRICING[model.split('/').pop() ?? ''] ?? null;
}

/** Human-friendly label for a model; falls back to the bare name. */
export function modelLabel(model: string | null | undefined): string {
  if (!model) return '—';
  return pricingEntry(model)?.label ?? (model.split('/').pop() ?? model);
}

/** Returns input cost per token (USD), or null if model is unknown. */
export function inputCostPerToken(model: string | null | undefined): number | null {
  const entry = pricingEntry(model);
  if (!entry) return null;
  return entry.input_per_1m / 1_000_000;
}

/** Returns output cost per token (USD), or null if model is unknown. */
export function outputCostPerToken(model: string | null | undefined): number | null {
  const entry = pricingEntry(model);
  if (!entry || entry.output_per_1m == null) return null;
  return entry.output_per_1m / 1_000_000;
}

/** Cost per call given mean token counts. */
export function costPerCall(model: string | null | undefined, meanInput: number, meanOutput: number): number | null {
  const inCost = inputCostPerToken(model);
  const outCost = outputCostPerToken(model);
  if (inCost == null) return null;
  return meanInput * inCost + meanOutput * (outCost ?? 0);
}

interface RegistryResponse {
  pricing?: Record<string, { input_per_1m?: number; output_per_1m?: number }>;
}

let hydrationPromise: Promise<boolean> | null = null;

/**
 * Merge live gateway pricing into MODEL_PRICING (fetch-once per page load).
 * Resolves true when dynamic pricing was applied, false on any failure —
 * in which case the static table above keeps serving (fail-open). Existing
 * entries keep their curated labels; new models get a derived label.
 */
export function hydrateModelPricing(): Promise<boolean> {
  if (hydrationPromise) return hydrationPromise;
  hydrationPromise = (async () => {
    try {
      const resp = await fetch('/api/models', { cache: 'no-store' });
      if (!resp.ok) return false;
      const data = (await resp.json()) as RegistryResponse | null;
      const pricing = data?.pricing;
      if (!pricing || typeof pricing !== 'object') return false;
      let merged = 0;
      for (const [model, costs] of Object.entries(pricing)) {
        const input = Number(costs?.input_per_1m);
        if (!Number.isFinite(input)) continue;
        const output = Number(costs?.output_per_1m);
        MODEL_PRICING[model] = {
          label: MODEL_PRICING[model]?.label ?? model.split('/').pop() ?? model,
          input_per_1m: input,
          ...(Number.isFinite(output) ? { output_per_1m: output } : {}),
        };
        merged += 1;
      }
      return merged > 0;
    } catch {
      return false;
    }
  })();
  return hydrationPromise;
}

/** Format a USD cost value for display. */
export function fmtCost(usd: number): string {
  if (usd >= 1) return `$${usd.toFixed(2)}`;
  if (usd >= 0.01) return `$${usd.toFixed(4)}`;
  return `$${usd.toFixed(6)}`;
}
