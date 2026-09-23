'use client'
import { Dialog, DialogPanel } from '@headlessui/react'
import { AlertTriangle } from 'lucide-react'

interface Props {
  isOpen: boolean
  title: string
  message: string
  confirmLabel: string
  confirmColor?: 'red' | 'blue'
  onConfirm: () => void
  onClose: () => void
}

export function ConfirmDialog({
  isOpen,
  title,
  message,
  confirmLabel,
  confirmColor = 'red',
  onConfirm,
  onClose,
}: Props) {
  const confirmStyles =
    confirmColor === 'red'
      ? 'bg-red-600 hover:bg-red-700 text-white'
      : 'bg-blue-600 hover:bg-blue-700 text-white'

  return (
    <Dialog open={isOpen} onClose={onClose} className="relative z-50">
      <div className="fixed inset-0 bg-black/40 backdrop-blur-sm" aria-hidden="true" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="bg-white rounded-2xl shadow-2xl max-w-sm w-full p-6">
          <div className="flex items-start gap-3 mb-4">
            <div className={`flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-full ${confirmColor === 'red' ? 'bg-red-100' : 'bg-blue-100'}`}>
              <AlertTriangle className={`h-4 w-4 ${confirmColor === 'red' ? 'text-red-600' : 'text-blue-600'}`} />
            </div>
            <div>
              <h2 className="text-base font-semibold text-slate-900">{title}</h2>
              <p className="mt-1 text-sm text-slate-500">{message}</p>
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <button
              onClick={onClose}
              autoFocus
              className="rounded-lg px-4 py-2 text-sm font-medium text-slate-600 border border-slate-200 hover:bg-slate-50 active:scale-95 transition-all"
            >
              Cancel
            </button>
            <button
              onClick={onConfirm}
              className={`rounded-lg px-4 py-2 text-sm font-semibold active:scale-95 transition-all shadow-sm ${confirmStyles}`}
            >
              {confirmLabel}
            </button>
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
