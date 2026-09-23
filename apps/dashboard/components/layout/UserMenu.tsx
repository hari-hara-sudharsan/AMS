'use client'

import { useEffect, useRef, useState } from 'react'
import { LogOut, User as UserIcon, ChevronDown } from 'lucide-react'

interface SessionUser {
  email: string
  isSuperAdmin: boolean
}

export default function UserMenu() {
  const [user, setUser] = useState<SessionUser | null>(null)
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let active = true
    fetch('/api/auth/me')
      .then((r) => (r.ok ? r.json() : { user: null }))
      .then((d) => {
        if (active) setUser(d?.user ?? null)
      })
      .catch(() => {})
    return () => {
      active = false
    }
  }, [])

  useEffect(() => {
    function onClick(e: MouseEvent) {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setOpen(false)
      }
    }
    document.addEventListener('mousedown', onClick)
    return () => document.removeEventListener('mousedown', onClick)
  }, [])

  async function handleLogout() {
    setLoading(true)
    try {
      await fetch('/api/auth/logout', { method: 'POST' })
    } catch {
      /* ignore */
    }
    window.location.assign('/login')
  }

  if (!user) return null

  const initial = user.email.charAt(0).toUpperCase()

  return (
    <div className="relative" ref={menuRef}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-2 rounded-lg px-2 py-1 hover:bg-slate-100 transition-colors"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className="flex h-7 w-7 items-center justify-center rounded-full bg-blue-600 text-xs font-semibold text-white">
          {initial}
        </span>
        <span className="hidden sm:block max-w-[160px] truncate text-xs font-medium text-slate-600">
          {user.email}
        </span>
        <ChevronDown size={14} className="text-slate-400" />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 mt-2 w-56 rounded-lg bg-white shadow-lg ring-1 ring-slate-200 py-1 z-50"
        >
          <div className="px-3 py-2 border-b border-slate-100">
            <div className="flex items-center gap-2">
              <UserIcon size={14} className="text-slate-400" />
              <span className="text-xs font-medium text-slate-700 truncate">{user.email}</span>
            </div>
            {user.isSuperAdmin && (
              <span className="mt-1 inline-block rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold text-amber-700">
                Super admin
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={handleLogout}
            disabled={loading}
            role="menuitem"
            className="w-full flex items-center gap-2 px-3 py-2 text-left text-xs font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-60"
          >
            <LogOut size={14} className="text-slate-400" />
            {loading ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
      )}
    </div>
  )
}
