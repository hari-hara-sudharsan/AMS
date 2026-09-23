'use client';

import { useEffect, useState } from 'react';
import { AlertTriangle } from 'lucide-react';

export interface PendingAgent {
  fingerprint: string;
  project_key: string;
  tags: Record<string, string>;
  tag_provenance?: Record<string, { source?: string; confidence?: number }> | null;
  sample_system_prompt?: string;
  sample_trace_ids?: string[];
  first_seen?: string;
  last_seen?: string;
  status?: 'pending' | 'active';
  confidence?: number | null;
  source?: string | null;
}

interface UntaggedBannerProps {
  onRegister: (pending: PendingAgent[]) => void;
}

// Persistent (non-dismissible) banner: it disappears only when the pending
// list empties — accidental dismissal would hide unreviewed identities.
export function UntaggedBanner({ onRegister }: UntaggedBannerProps) {
  const [pending, setPending] = useState<PendingAgent[]>([]);

  useEffect(() => {
    fetch('/api/discovery/pending')
      .then(r => (r.ok ? r.json() : null))
      .then((data: PendingAgent[] | null) => {
        if (Array.isArray(data) && data.length > 0) setPending(data);
      })
      .catch(() => {/* fail-quiet */});
  }, []);

  if (pending.length === 0) return null;

  const reviewCount = pending.filter(p => p.status === 'active').length;
  const isReview = reviewCount > 0;

  return (
    <div
      role="alert"
      className="flex items-center gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-900"
    >
      <AlertTriangle size={16} className="flex-shrink-0 text-amber-500" />
      <span className="flex-1">
        {isReview ? (
          <>
            <strong>Unknown project detected</strong> —{' '}
            <strong>{reviewCount}</strong> agent{reviewCount !== 1 ? 's' : ''} auto-classified from traces are awaiting review.
          </>
        ) : (
          <>
            <strong>Unattributed traffic detected</strong> —{' '}
            <strong>{pending.length}</strong> unknown agent{pending.length !== 1 ? 's' : ''} discovered from traces.
          </>
        )}
      </span>
      <button
        onClick={() => onRegister(pending)}
        className="flex-shrink-0 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-amber-600 focus:outline-none focus-visible:ring-2 focus-visible:ring-amber-400"
      >
        {isReview ? 'Review' : 'Register project & agents'}
      </button>
    </div>
  );
}
