'use client';

/**
 * Backend persistence for uploaded agent docs ("Upload your agent").
 *
 * Saved workflows live in Postgres (Control Plane, table `playground_workflows`)
 * behind the dashboard BFF at `/api/playground/workflows`, so they survive across
 * browsers and devices. This is DB-only — there is no localStorage fallback; if
 * the backend is unreachable the list is empty and save/delete surface an error.
 */

import { useCallback, useEffect, useState } from 'react';
import { parseAgentDoc, type NormalizedAgentDoc } from './agent-doc';

const API_BASE = '/api/playground/workflows';

export interface StoredAgentDoc {
  /** Unique storage id (slug + suffix when needed). */
  storageId: string;
  savedAt: string; // ISO
  doc: NormalizedAgentDoc;
}

interface RawStoredEntry {
  storageId?: unknown;
  savedAt?: unknown;
  doc?: Partial<NormalizedAgentDoc> | null;
}

/** Re-validate a stored entry from the backend; corrupt/stale rows are dropped. */
function toStored(entry: RawStoredEntry): StoredAgentDoc | null {
  if (typeof entry?.storageId !== 'string' || entry?.doc == null) return null;
  const raw = entry.doc;
  const revalidated = parseAgentDoc({
    project: raw.project,
    team: raw.team,
    feature: raw.feature,
    environment: raw.environment,
    description: raw.description || undefined,
    agents: (raw.agents ?? []).map((a: NormalizedAgentDoc['agents'][number]) => ({
      name: a.name,
      description: a.description || undefined,
      receivesFrom: a.receivesFrom?.length ? a.receivesFrom : undefined,
      systemPrompt: a.systemPrompt || undefined,
    })),
    sampleRequest: raw.generatedSampleRequest ? undefined : raw.sampleRequest,
  });
  if (!revalidated.ok) return null;
  return {
    storageId: entry.storageId,
    savedAt: typeof entry.savedAt === 'string' ? entry.savedAt : new Date().toISOString(),
    doc: revalidated.doc,
  };
}

/** React hook: list + CRUD over saved agent docs (backed by Postgres). */
export function useAgentDocs() {
  const [docs, setDocs] = useState<StoredAgentDoc[]>([]);

  const reload = useCallback(async () => {
    try {
      const res = await fetch(API_BASE, { cache: 'no-store' });
      if (!res.ok) {
        setDocs([]);
        return;
      }
      const data = await res.json();
      if (!Array.isArray(data)) {
        setDocs([]);
        return;
      }
      setDocs(
        data
          .map((e) => toStored(e as RawStoredEntry))
          .filter((d): d is StoredAgentDoc => d !== null),
      );
    } catch {
      setDocs([]);
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [reload]);

  const saveDoc = useCallback(
    async (doc: NormalizedAgentDoc, existingStorageId?: string): Promise<StoredAgentDoc> => {
      const res = await fetch(API_BASE, {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ project: doc.project, doc, storageId: existingStorageId }),
      });
      if (!res.ok) throw new Error(`Failed to save workflow (${res.status})`);
      const saved = toStored((await res.json()) as RawStoredEntry);
      if (!saved) throw new Error('Backend returned an invalid workflow');
      setDocs((prev) => [saved, ...prev.filter((d) => d.storageId !== saved.storageId)]);
      return saved;
    },
    [],
  );

  const deleteDoc = useCallback(async (storageId: string): Promise<void> => {
    const res = await fetch(`${API_BASE}/${encodeURIComponent(storageId)}`, { method: 'DELETE' });
    if (!res.ok && res.status !== 204) throw new Error(`Failed to delete workflow (${res.status})`);
    setDocs((prev) => prev.filter((d) => d.storageId !== storageId));
  }, []);

  return { docs, saveDoc, deleteDoc };
}

/** Serialize a stored doc back to the simple upload format (for Export). */
export function exportAgentDocJson(doc: NormalizedAgentDoc): string {
  return JSON.stringify(
    {
      project: doc.project,
      ...(doc.description ? { description: doc.description } : {}),
      agents: doc.agents.map((a) => ({
        name: a.name,
        ...(a.description ? { description: a.description } : {}),
        ...(a.receivesFrom.length ? { receivesFrom: a.receivesFrom } : {}),
        model: a.model,
        ...(a.systemPrompt ? { systemPrompt: a.systemPrompt } : {}),
      })),
      ...(doc.generatedSampleRequest ? {} : { sampleRequest: doc.sampleRequest }),
    },
    null,
    2,
  );
}
