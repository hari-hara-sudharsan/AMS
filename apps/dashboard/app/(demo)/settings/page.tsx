'use client'

import { useState } from 'react'
import { Settings, DollarSign, GitBranch, Key, Cpu, Sliders, HelpCircle, PlusCircle } from 'lucide-react'
import ControlsPanel from '@/components/settings/ControlsPanel'
import BudgetPanel from '@/components/settings/BudgetPanel'
import RoutingTablePanel from '@/components/settings/RoutingTablePanel'
import VirtualKeyPanel from '@/components/settings/VirtualKeyPanel'
import CompressorPanel from '@/components/settings/CompressorPanel'
import SdkHelpModal from '@/components/settings/SdkHelpModal'
import { RegisterAgentsModal } from '@/components/agents/RegisterAgentsModal'
import { useProject } from '@/lib/ProjectContext'

const TABS = [
  { id: 'controls',       label: 'Controls',       icon: Sliders   },
  { id: 'budgets',        label: 'Budgets',         icon: DollarSign },
  { id: 'routing',        label: 'Routing Tables',  icon: GitBranch  },
  { id: 'virtual-keys',   label: 'Virtual Keys',    icon: Key        },
  { id: 'compressor',     label: 'Compressor',      icon: Cpu        },
]

export default function SettingsPage() {
  const { project: projectId, projects, setProject } = useProject()
  const [activeTab, setActiveTab] = useState('controls')
  const [helpOpen, setHelpOpen] = useState(false)
  const [registerOpen, setRegisterOpen] = useState(false)

  return (
    <div className="max-w-5xl mx-auto">
      {/* Page header */}
      <div className="mb-5 flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-slate-100 flex items-center justify-center">
          <Settings size={15} className="text-slate-500" />
        </div>
        <div>
          <h1 className="text-base font-semibold text-slate-900 leading-tight">Platform Settings</h1>
          <p className="text-xs text-slate-400 mt-0.5">
            Manage budgets, routing tables, optimization controls, API keys, and prompt compression.
          </p>
        </div>
        <button
          onClick={() => setRegisterOpen(true)}
          className="ml-auto flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 transition-colors"
        >
          <PlusCircle size={14} />
          Register project
        </button>
        <button
          onClick={() => setHelpOpen(true)}
          className="flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-800 transition-colors"
        >
          <HelpCircle size={14} />
          SDK Setup Guide
        </button>
      </div>

      <SdkHelpModal open={helpOpen} onClose={() => setHelpOpen(false)} />
      <RegisterAgentsModal open={registerOpen} onClose={() => setRegisterOpen(false)} />

      {/* Project selector — all settings below are scoped to this project */}
      <div className="mb-5 flex flex-wrap items-center gap-3 bg-white border border-slate-200 rounded-xl px-4 py-3">
        <label htmlFor="settings-project" className="text-xs font-semibold text-slate-600">Project</label>
        <select
          id="settings-project"
          value={projectId}
          onChange={e => setProject(e.target.value)}
          className="rounded-lg border border-slate-200 px-3 py-1.5 text-sm text-slate-900 bg-white focus:border-blue-400 focus:ring-1 focus:ring-blue-400 outline-none min-w-56"
        >
          <option value="">Select a project…</option>
          {projects.map(p => (
            <option key={p} value={p}>{p}</option>
          ))}
        </select>
        {projectId ? (
          <span className="flex items-center gap-1.5 text-xs text-slate-500">
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500" />
            Settings apply to <span className="font-semibold text-slate-800">{projectId}</span>
          </span>
        ) : (
          <span className="flex items-center gap-1.5 text-xs text-amber-600">
            <span className="w-1.5 h-1.5 rounded-full bg-amber-400" />
            Choose a project to enable project-scoped operations.
          </span>
        )}
      </div>

      {/* Tab bar */}
      <div className="flex gap-1 bg-slate-100 rounded-xl p-1 mb-5">
        {TABS.map(tab => {
          const Icon = tab.icon
          const active = activeTab === tab.id
          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-medium transition-colors flex-1 justify-center
                ${active
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-500 hover:text-slate-700 hover:bg-slate-50'
                }`}
            >
              <Icon size={12} />
              <span className="hidden sm:inline">{tab.label}</span>
            </button>
          )
        })}
      </div>

      {/* Panel content */}
      <div>
        {activeTab === 'controls'     && <ControlsPanel projectId={projectId} />}
        {activeTab === 'budgets'      && <BudgetPanel projectId={projectId} />}
        {activeTab === 'routing'      && <RoutingTablePanel projectId={projectId} />}
        {activeTab === 'virtual-keys' && <VirtualKeyPanel projectId={projectId} />}
        {activeTab === 'compressor'   && <CompressorPanel />}
      </div>
    </div>
  )
}
