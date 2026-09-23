import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import SdkHelpModal from '@/components/settings/SdkHelpModal'

// NOTE: The settings page itself is intentionally NOT rendered here. It calls
// useProject() from ProjectContext, which requires provider wiring + MSW-backed
// fetches (see overview-page.test.tsx). SdkHelpModal is self-contained and
// receives open/onClose props, so we test it directly for high signal.

function ensureClipboard() {
  const writeText = vi.fn().mockResolvedValue(undefined)
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  })
  return writeText
}

describe('SdkHelpModal', () => {
  it('renders title and reassurance line when open', () => {
    render(<SdkHelpModal open={true} onClose={vi.fn()} />)
    expect(screen.getByText('SDK Setup Guide')).toBeInTheDocument()
    expect(screen.getByText(/routed, costed, and attributed/i)).toBeInTheDocument()
  })

  it('is not rendered when open=false', () => {
    render(<SdkHelpModal open={false} onClose={vi.fn()} />)
    expect(screen.queryByText('SDK Setup Guide')).not.toBeInTheDocument()
  })

  it('shows Quickstart content by default including the install snippet', () => {
    render(<SdkHelpModal open={true} onClose={vi.fn()} />)
    expect(screen.getByText(/Initialize once, wrap the client once/i)).toBeInTheDocument()
    expect(screen.getByText(/pip install -e \./i)).toBeInTheDocument()
  })

  it('switching to the LangChain tab reveals its content and hides Quickstart intro', async () => {
    const user = userEvent.setup()
    render(<SdkHelpModal open={true} onClose={vi.fn()} />)
    await user.click(screen.getByRole('button', { name: /LangChain/i }))
    expect(screen.getByText(/wrap llm\.root_async_client/i)).toBeInTheDocument()
    expect(
      screen.queryByText(/Initialize once, wrap the client once/i)
    ).not.toBeInTheDocument()
  })

  it('copy button writes the code snippet to the clipboard', async () => {
    const user = userEvent.setup()
    const writeText = ensureClipboard()
    render(<SdkHelpModal open={true} onClose={vi.fn()} />)
    const copyButtons = screen.getAllByRole('button', { name: /Copy code/i })
    await user.click(copyButtons[0])
    expect(writeText).toHaveBeenCalled()
    expect(writeText.mock.calls[0][0]).toContain('pip install')
  })

  it('clicking the X close button calls onClose', async () => {
    const onClose = vi.fn()
    const user = userEvent.setup()
    render(<SdkHelpModal open={true} onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: /Close/i }))
    expect(onClose).toHaveBeenCalled()
  })
})
