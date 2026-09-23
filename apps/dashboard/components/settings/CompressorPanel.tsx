'use client'

import { useState } from 'react'
import { Zap } from 'lucide-react'
import { api } from '@/lib/api'
import type { CompressResponse } from '@/lib/types'

type Msg = { type: 'success' | 'error'; text: string }

export default function CompressorPanel() {
  const [text, setText] = useState('')
  const [targetRatio, setTargetRatio] = useState(0.5)
  const [loading, setLoading] = useState(false)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [result, setResult] = useState<CompressResponse | null>(null)

  async function compress() {
    if (!text.trim()) { setMsg({ type: 'error', text: 'Prompt text required' }); return }
    setLoading(true); setMsg(null); setResult(null)
    try {
      const res = await api.compressor.compress({ text: text.trim(), target_ratio: targetRatio })
      setResult(res)
    } catch (e) {
      const errMsg = e instanceof Error ? e.message : 'Compression failed'
      setMsg({ type: 'error', text: errMsg.includes('503') ? 'Compressor service unavailable — model may not be loaded.' : errMsg })
    } finally { setLoading(false) }
  }

  const tokensIn = result?.original_tokens ?? 0
  const tokensOut = result?.compressed_tokens ?? 0
  const saved = tokensIn - tokensOut
  const pctSaved = tokensIn > 0 ? ((saved / tokensIn) * 100).toFixed(1) : '0'

  return (
    <div className="space-y-4">
      <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
        <div className="px-4 py-3 border-b border-slate-100">
          <span className="text-sm font-semibold text-slate-800">Prompt Compressor</span>
          <p className="text-xs text-slate-400 mt-0.5">Test LLMLingua-2 prompt compression (port 8004).</p>
        </div>
        <div className="px-4 py-4 space-y-3">
          <textarea
            value={text}
            onChange={e => setText(e.target.value)}
            placeholder="Paste your prompt here…"
            rows={8}
            className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-900 placeholder-slate-400 focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none resize-y bg-slate-50"
          />
          <div className="flex items-center gap-3">
            <span className="text-xs text-slate-500 w-28 flex-shrink-0">Target Ratio</span>
            <input
              type="range" min="0.1" max="0.9" step="0.05"
              value={targetRatio}
              onChange={e => setTargetRatio(parseFloat(e.target.value))}
              className="w-40 accent-blue-600"
            />
            <span className="text-sm font-medium text-slate-700 w-10">{(targetRatio * 100).toFixed(0)}%</span>
            <span className="text-xs text-slate-400">of original tokens to keep</span>
          </div>
          <div className="flex items-center gap-3">
            <button onClick={compress} disabled={loading}
              className="flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50 transition-colors">
              <Zap size={12} />{loading ? 'Compressing…' : 'Compress'}
            </button>
            {msg && (
              <span className={`text-xs ${msg.type === 'success' ? 'text-emerald-600' : 'text-red-600'}`}>{msg.text}</span>
            )}
          </div>
        </div>
      </div>

      {result && (
        <div className="bg-white border border-slate-200 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-100">
            <span className="text-sm font-semibold text-slate-800">Compression Result</span>
          </div>
          <div className="px-4 py-4 space-y-4">
            <div className="grid grid-cols-4 gap-3">
              {[
                { label: 'Original Tokens', value: tokensIn.toLocaleString() },
                { label: 'Compressed Tokens', value: tokensOut.toLocaleString() },
                { label: 'Tokens Saved', value: saved.toLocaleString() },
                { label: 'Reduction', value: `${pctSaved}%` },
              ].map(({ label, value }) => (
                <div key={label} className="bg-slate-50 rounded-lg border border-slate-100 p-3">
                  <p className="text-xs text-slate-500 mb-1">{label}</p>
                  <p className="text-lg font-semibold text-slate-900">{value}</p>
                </div>
              ))}
            </div>
            <div>
              <p className="text-xs font-medium text-slate-600 mb-2">Compressed Text</p>
              <div className="bg-slate-50 rounded-lg border border-slate-200 px-3 py-2.5 text-sm text-slate-800 whitespace-pre-wrap break-words max-h-64 overflow-y-auto">
                {result.compressed_text}
              </div>
            </div>
            <p className="text-xs text-slate-400">
              Ratio achieved: {(result.ratio_achieved * 100).toFixed(1)}% of original (target was {(targetRatio * 100).toFixed(0)}%)
            </p>
          </div>
        </div>
      )}
    </div>
  )
}
