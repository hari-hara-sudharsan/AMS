/**
 * GENERATED FILE - DO NOT EDIT.
 *
 * Rendered from packages/ae-contracts/ae_contracts/pricing.py by
 * `python scripts/sync_contracts.py`. Edit the rate card there and regenerate; CI runs
 * `--check` and fails on drift.
 *
 * Prices are USD per 1,000,000 tokens.
 */

export interface ModelPricing {
  label: string;
  input_per_1m: number;
  output_per_1m?: number;
}

export const MODEL_PRICING: Record<string, ModelPricing> = {
  'tier-high':           { label: 'GPT-5.6 Sol', input_per_1m: 5.00, output_per_1m: 15.00 },
  'azure/gpt-5.6-sol':   { label: 'GPT-5.6 Sol (Azure)', input_per_1m: 5.00, output_per_1m: 15.00 },
  'gpt-5.6-sol':         { label: 'GPT-5.6 Sol (Azure)', input_per_1m: 5.00, output_per_1m: 15.00 },
  'tier-mid':            { label: 'GPT-5.6 Terra', input_per_1m: 2.50, output_per_1m: 10.00 },
  'azure/gpt-5.6-terra': { label: 'GPT-5.6 Terra (Azure)', input_per_1m: 2.50, output_per_1m: 10.00 },
  'gpt-5.6-terra':       { label: 'GPT-5.6 Terra (Azure)', input_per_1m: 2.50, output_per_1m: 10.00 },
  'tier-low':            { label: 'GPT-5.6 Luna', input_per_1m: 0.15, output_per_1m: 0.60 },
  'azure/gpt-5.6-luna':  { label: 'GPT-5.6 Luna (Azure)', input_per_1m: 0.15, output_per_1m: 0.60 },
  'gpt-5.6-luna':        { label: 'GPT-5.6 Luna (Azure)', input_per_1m: 0.15, output_per_1m: 0.60 },
  'gpt-5.2-chat':        { label: 'GPT-5.2 Chat', input_per_1m: 5.00, output_per_1m: 15.00 },
  'azure/gpt-5.2-chat':  { label: 'GPT-5.2 Chat (Azure)', input_per_1m: 5.00, output_per_1m: 15.00 },
  'gpt-4o':              { label: 'GPT-4o', input_per_1m: 2.50, output_per_1m: 10.00 },
  'azure/gpt-4o':        { label: 'GPT-4o (Azure)', input_per_1m: 2.50, output_per_1m: 10.00 },
  'gpt-4o-mini':         { label: 'GPT-4o Mini', input_per_1m: 0.15, output_per_1m: 0.60 },
  'azure/gpt-4o-mini':   { label: 'GPT-4o Mini (Azure)', input_per_1m: 0.15, output_per_1m: 0.60 },
  'sol':                 { label: 'GPT-5.6 Sol (Azure)', input_per_1m: 5.00, output_per_1m: 15.00 },
  'terra':               { label: 'GPT-5.6 Terra (Azure)', input_per_1m: 2.50, output_per_1m: 10.00 },
  'luna':                { label: 'GPT-5.6 Luna (Azure)', input_per_1m: 0.15, output_per_1m: 0.60 },
  'claude-sonnet-4-6':   { label: 'Claude Sonnet 4.6', input_per_1m: 3.00, output_per_1m: 15.00 },
  'claude-haiku-4-5':    { label: 'Claude Haiku 4.5', input_per_1m: 0.80, output_per_1m: 4.00 },
  'claude-opus-4-8':     { label: 'Claude Opus 4.8', input_per_1m: 15.00, output_per_1m: 75.00 },
};

/** Batch API headline discount vs synchronous calls. */
export const BATCH_API_DISCOUNT = 0.5;
