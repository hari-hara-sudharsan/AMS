'use client'
import { Dialog, DialogPanel } from '@headlessui/react'
import { AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/Button'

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
  return (
    <Dialog open={isOpen} onClose={onClose} className="relative z-50">
      <div className="fixed inset-0 bg-graphite-950/30 backdrop-blur-sm" aria-hidden="true" />
      <div className="fixed inset-0 flex items-center justify-center p-4">
        <DialogPanel className="bg-white rounded-2xl shadow-ams-md border border-graphite-200/80 max-w-sm w-full p-6">
          <div className="flex items-start gap-3 mb-5">
            <div
              className={`flex h-10 w-10 flex-shrink-0 items-center justify-center rounded-xl ${
                confirmColor === 'red' ? 'bg-danger-50 text-danger-600' : 'bg-accent-50 text-accent-600'
              }`}
            >
              <AlertTriangle className="h-4 w-4" aria-hidden />
            </div>
            <div>
              <h2 className="text-title-sm text-graphite-950">{title}</h2>
              <p className="mt-1.5 text-body-sm text-graphite-500 leading-relaxed">{message}</p>
            </div>
          </div>
          <div className="flex justify-end gap-2">
            <Button variant="secondary" size="sm" onClick={onClose} autoFocus>
              Cancel
            </Button>
            <Button
              variant={confirmColor === 'red' ? 'danger' : 'primary'}
              size="sm"
              onClick={onConfirm}
            >
              {confirmLabel}
            </Button>
          </div>
        </DialogPanel>
      </div>
    </Dialog>
  )
}
