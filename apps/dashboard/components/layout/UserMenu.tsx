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
        className="flex items-center gap-2 rounded-xl px-2 py-1.5 hover:bg-white/80 transition-colors duration-200 ams-focus-ring"
        aria-haspopup="menu"
        aria-expanded={open}
      >
        <span className="flex h-8 w-8 items-center justify-center rounded-full bg-graphite-950 text-xs font-semibold text-white">
          {initial}
        </span>
        <span className="hidden md:block max-w-[140px] truncate text-xs font-medium text-graphite-600">
          {user.email}
        </span>
        <ChevronDown size={14} className="text-graphite-400 hidden sm:block" aria-hidden />
      </button>

      {open && (
        <div
          role="menu"
          className="absolute right-0 mt-2 w-56 rounded-xl bg-white shadow-ams-md ring-1 ring-graphite-200/80 py-1 z-50 origin-top-right animate-[fadeIn_150ms_ease-out]"
        >
          <div className="px-3 py-2.5 border-b border-graphite-100">
            <div className="flex items-center gap-2">
              <UserIcon size={14} className="text-graphite-400" aria-hidden />
              <span className="text-xs font-medium text-graphite-700 truncate">{user.email}</span>
            </div>
            {user.isSuperAdmin && (
              <span className="mt-1.5 inline-block rounded-md bg-warning-50 px-1.5 py-0.5 text-[10px] font-semibold text-warning-700">
                Super admin
              </span>
            )}
          </div>
          <button
            type="button"
            onClick={handleLogout}
            disabled={loading}
            role="menuitem"
            className="w-full flex items-center gap-2 px-3 py-2.5 text-left text-xs font-medium text-graphite-600 hover:bg-canvas-50 disabled:opacity-60 ams-focus-ring"
          >
            <LogOut size={14} className="text-graphite-400" aria-hidden />
            {loading ? 'Signing out…' : 'Sign out'}
          </button>
        </div>
      )}
    </div>
  )
}
