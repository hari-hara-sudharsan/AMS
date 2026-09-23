import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ConfirmDialog } from '@/features/action-items/components/ConfirmDialog'

describe('ConfirmDialog (UI-03)', () => {
  const baseProps = {
    isOpen: true,
    title: 'Dismiss action item?',
    message: 'Dismiss this action item? It will be marked dismissed and removed from the open list. This cannot be undone.',
    confirmLabel: 'Dismiss Item',
    confirmColor: 'red' as const,
    onConfirm: vi.fn(),
    onClose: vi.fn(),
  }

  it('renders dialog with title and message', () => {
    render(<ConfirmDialog {...baseProps} />)
    expect(screen.getByText('Dismiss action item?')).toBeInTheDocument()
    expect(screen.getByText(/Dismiss this action item/i)).toBeInTheDocument()
  })

  it('Cancel button is present', () => {
    render(<ConfirmDialog {...baseProps} />)
    expect(screen.getByRole('button', { name: /Cancel/i })).toBeInTheDocument()
  })

  it('Confirm button has the confirmLabel text', () => {
    render(<ConfirmDialog {...baseProps} />)
    expect(screen.getByRole('button', { name: /Dismiss Item/i })).toBeInTheDocument()
  })

  it('clicking confirm calls onConfirm', async () => {
    const user = userEvent.setup()
    const onConfirm = vi.fn()
    render(<ConfirmDialog {...baseProps} onConfirm={onConfirm} />)
    await user.click(screen.getByRole('button', { name: /Dismiss Item/i }))
    expect(onConfirm).toHaveBeenCalled()
  })

  it('clicking cancel calls onClose', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<ConfirmDialog {...baseProps} onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: /Cancel/i }))
    expect(onClose).toHaveBeenCalled()
  })

  it('dialog is not rendered when isOpen=false', () => {
    render(<ConfirmDialog {...baseProps} isOpen={false} />)
    expect(screen.queryByText('Dismiss action item?')).not.toBeInTheDocument()
  })
})
