'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api'
import type { FeatureSettings } from '@/lib/types'

interface Props { projectId: string }

/** Platform default — must match feature_settings.DEFAULT_SIMILARITY_THRESHOLD (0.92).
 *  This field used to be pre-filled with 0.8, which silently loosened the cache. */
const DEFAULT_SIMILARITY = '0.92'
const DEFAULT_TTL = '3600'

function Toggle({ value, onChange }: { value: boolean; onChange: (v: boolean) => void }) {
  return (
    <button
      type="button"
      onClick={() => onChange(!value)}
      className={`relative inline-flex h-6 w-11 flex-shrink-0 items-center rounded-full transition-colors focus:outline-none ${value ? 'bg-blue-600' : 'bg-slate-200'}`}
    >
      <span className={`inline-block h-4 w-4 transform rounded-full bg-white shadow transition-transform ${value ? 'translate-x-6' : 'translate-x-1'}`} />
    </button>
  )
}

type Msg = { type: 'success' | 'error'; text: string }

const inputCls = 'rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none'

export default function ControlsPanel({ projectId }: Props) {
  // Cache is enrolled per (project, feature), so it needs its own feature field.
  const [cacheFeature, setCacheFeature] = useState('')
  const [cacheEnabled, setCacheEnabled] = useState(false)
  const [simThreshold, setSimThreshold] = useState(DEFAULT_SIMILARITY)
  const [ttl, setTtl] = useState(DEFAULT_TTL)
  const [cacheLoading, setCacheLoading] = useState(false)
  const [cacheMsg, setCacheMsg] = useState<Msg | null>(null)

  const [compressEnabled, setCompressEnabled] = useState(false)
  const [feature, setFeature] = useState('')
  const [compressLoading, setCompressLoading] = useState(false)
  const [compressMsg, setCompressMsg] = useState<Msg | null>(null)

  // Live state from the control plane. Without this the panel showed hardcoded
  // defaults on every load, so it always misreported what was configured.
  const [settings, setSettings] = useState<FeatureSettings | null>(null)
  const [settingsError, setSettingsError] = useState<string | null>(null)

  const loadSettings = useCallback(async () => {
    if (!projectId) { setSettings(null); return }
    setSettingsError(null)
    try { setSettings(await api.controlPlane.getFeatureSettings(projectId)) }
    catch { setSettingsError('Could not load current settings.'); setSettings(null) }
  }, [projectId])

  useEffect(() => { loadSettings() }, [loadSettings])

  // Reflect the stored row for whichever feature the operator has typed.
  useEffect(() => {
    const row = settings?.cache.find(c => c.feature === cacheFeature.trim())
    if (!row) return
    setCacheEnabled(row.enabled)
    setSimThreshold(row.similarity_threshold != null ? String(row.similarity_threshold) : DEFAULT_SIMILARITY)
    setTtl(row.ttl != null ? String(row.ttl) : DEFAULT_TTL)
  }, [settings, cacheFeature])

  useEffect(() => {
    const row = settings?.compression.find(c => c.feature === feature.trim())
    if (row) setCompressEnabled(row.enabled)
  }, [settings, feature])

  async function applyCache() {
    if (!projectId) { setCacheMsg({ type: 'error', text: 'Select a project first' }); return }
    if (!cacheFeature.trim()) { setCacheMsg({ type: 'error', text: 'Feature name required' }); return }
    setCacheLoading(true); setCacheMsg(null)
    try {
      const res = await api.controlPlane.toggleCache({
        project_id: projectId,
        feature: cacheFeature.trim(),
        enabled: cacheEnabled,
        similarity_threshold: parseFloat(simThreshold) || undefined,
        ttl: parseInt(ttl) || undefined,
      })
      setCacheMsg({
        type: 'success',
        text: `Cache ${res.enabled ? 'enabled' : 'disabled'} for "${res.feature}" — ${res.status}`,
      })
      loadSettings()
    } catch (e) {
      setCacheMsg({ type: 'error', text: e instanceof Error ? e.message : 'Request failed' })
    } finally { setCacheLoading(false) }
  }

  async function applyCompression() {
    if (!projectId) { setCompressMsg({ type: 'error', text: 'Select a project first' }); return }
    if (!feature.trim()) { setCompressMsg({ type: 'error', text: 'Feature name required' }); return }
    setCompressLoading(true); setCompressMsg(null)
    try {
      const res = await api.controlPlane.toggleCompression({
        project_id: projectId,
        feature: feature.trim(),
        enabled: compressEnabled,
      })
      setCompressMsg({ type: 'success', text: `Compression ${res.enabled ? 'enabled' : 'disabled'} for "${res.feature}" — ${res.status}` })
      loadSettings()
    } catch (e) {
      setCompressMsg({ type: 'error', text: e instanceof Error ? e.message : 'Request failed' })
    } finally { setCompressLoading(false) }
  }

  return (
    <div className="space-y-4">
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100 flex items-center justify-between">
          <span className="text-sm font-semibold text-slate-800">Semantic Cache</span>
          <span className="text-[11px] text-slate-400">
            {settingsError
              ? settingsError
              : settings
                ? `${settings.cache.filter(c => c.enabled).length} feature(s) enrolled`
                : 'Select a project'}
          </span>
        </div>
        <div className="px-4 py-4 space-y-4">
          <p className="text-xs text-slate-500">
            Caching is enrolled per feature. Un-enrolling a feature is what suppresses
            its cache — there is no global switch.
          </p>
          <div className="grid grid-cols-2 gap-3 max-w-sm">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Feature</label>
              <input type="text" value={cacheFeature} placeholder="e.g. chat"
                onChange={e => setCacheFeature(e.target.value)} className={`${inputCls} w-full`} />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Enabled</label>
              <div className="flex items-center gap-2 mt-1">
                <Toggle value={cacheEnabled} onChange={setCacheEnabled} />
                <span className="text-xs text-slate-400">{cacheEnabled ? 'On' : 'Off'}</span>
              </div>
            </div>
          </div>
          <div className="grid grid-cols-2 gap-3 max-w-sm">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Similarity Threshold</label>
              <div className="flex items-center gap-1.5">
                <input type="number" min="0" max="1" step="0.05" value={simThreshold}
                  onChange={e => setSimThreshold(e.target.value)} className={`${inputCls} w-24`} />
                <span className="text-xs text-slate-400">0–1</span>
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">TTL (seconds)</label>
              <input type="number" min="60" value={ttl}
                onChange={e => setTtl(e.target.value)} className={`${inputCls} w-28`} />
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button onClick={applyCache} disabled={cacheLoading}
              className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
              {cacheLoading ? 'Applying…' : 'Apply Cache Settings'}
            </button>
            {cacheMsg && (
              <span className={`text-xs ${cacheMsg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{cacheMsg.text}</span>
            )}
          </div>
        </div>
      </div>

      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">LLMLingua-2 Compression</span>
        </div>
        <div className="px-4 py-4 space-y-4">
          <div className="grid grid-cols-2 gap-3 max-w-sm">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Feature</label>
              <input type="text" value={feature} placeholder="e.g. summarize"
                onChange={e => setFeature(e.target.value)} className={`${inputCls} w-full`} />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Enabled</label>
              <div className="flex items-center gap-2 mt-1">
                <Toggle value={compressEnabled} onChange={setCompressEnabled} />
                <span className="text-xs text-slate-400">{compressEnabled ? 'On' : 'Off'}</span>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button onClick={applyCompression} disabled={compressLoading}
              className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
              {compressLoading ? 'Applying…' : 'Apply Compression Setting'}
            </button>
            {compressMsg && (
              <span className={`text-xs ${compressMsg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{compressMsg.text}</span>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
