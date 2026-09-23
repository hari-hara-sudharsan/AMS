/**
 * Shared types for the action-items feature.
 */
import { type LucideIcon } from 'lucide-react';

export interface LeverDef {
  key: string;
  label: string;
  description: string;
  validateGate: string;
  kinds: string[];
  Icon: LucideIcon;
}

export interface CompressPreview {
  compressed_text?: string;
  original_text?: string;
  original_tokens?: number;
  compressed_tokens?: number;
  ratio_achieved?: number;
  fallback_used?: boolean;
}

// Internal/technical payload keys that should never be shown to end users.
