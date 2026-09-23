'use client';

/**
 * Empty and loading placeholders — aligned with AMS tokens.
 */

export function Empty({ msg }: { msg: string }) {
  return (
    <p className="text-body-sm text-graphite-500 text-center py-12 px-6 leading-relaxed" role="status">
      {msg}
    </p>
  );
}

export function Loading() {
  return (
    <div className="flex items-center justify-center py-12 gap-2 text-caption text-graphite-500" role="status" aria-busy="true">
      <span className="w-3.5 h-3.5 border-2 border-graphite-300 border-t-transparent rounded-full animate-spin" aria-hidden />
      Loading…
    </div>
  );
}
