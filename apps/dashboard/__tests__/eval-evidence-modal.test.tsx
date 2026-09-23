import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { EvalEvidenceModal } from '@/features/action-items/components/EvalEvidenceModal'
import { DetectionEvidenceButton } from '@/features/action-items/components/DetectionEvidenceButton'
import type { PerTraceScore } from '@/lib/types'

const perTraceScores: PerTraceScore[] = [
  {
    trace_id: 'abcdef1234567890',
    score: 0.92,
    passed: true,
    reasoning: 'Candidate answered the request as well as the current model.',
    input_preview: 'What is the capital of France?',
    original_output: 'The capital of France is Paris.',
    candidate_output: 'Paris is the capital of France.',
    candidate_label: 'tier-mid',
  },
  {
    trace_id: null,
    score: 0.4,
    passed: false,
    reasoning: 'Compressed prompt dropped a key constraint.',
    input_preview: '',
    original_output: 'You are a careful assistant. Always cite sources.',
    candidate_output: 'You are an assistant.',
    candidate_label: '',
  },
]

const baseProps = {
  open: true,
  onClose: vi.fn(),
  feature: 'summarizer',
  kind: 'model_downgrade',
  perTraceScores,
  threshold: 0.7,
  evalScore: 0.66,
  evalScoreAt: '2026-07-15T10:00:00+00:00',
  langfuseHost: 'https://cloud.langfuse.com',
}

describe('EvalEvidenceModal', () => {
  it('does not render when open=false', () => {
    render(<EvalEvidenceModal {...baseProps} open={false} />)
    expect(screen.queryByText(/Quality evaluation/i)).not.toBeInTheDocument()
  })

  it('renders header with testcase count and pass/fail summary', () => {
    render(<EvalEvidenceModal {...baseProps} />)
    expect(screen.getByText(/Quality evaluation — summarizer/i)).toBeInTheDocument()
    expect(screen.getByText(/2 testcases evaluated/i)).toBeInTheDocument()
    // mean 0.66 < 0.7 → FAIL
    expect(screen.getByText(/FAIL/i)).toBeInTheDocument()
  })

  it('shows each testcase score and reasoning', () => {
    render(<EvalEvidenceModal {...baseProps} />)
    expect(screen.getByText('0.92')).toBeInTheDocument()
    expect(screen.getByText('0.40')).toBeInTheDocument()
    expect(screen.getByText(/Candidate answered the request/i)).toBeInTheDocument()
    expect(screen.getByText(/dropped a key constraint/i)).toBeInTheDocument()
  })

  it('labels a null-trace testcase as a prompt preview', () => {
    render(<EvalEvidenceModal {...baseProps} />)
    expect(screen.getByText(/prompt preview \(no live trace\)/i)).toBeInTheDocument()
  })

  it('expands a row to reveal before/after outputs', async () => {
    const user = userEvent.setup()
    render(<EvalEvidenceModal {...baseProps} />)
    // Original output hidden until expanded
    expect(screen.queryByText('The capital of France is Paris.')).not.toBeInTheDocument()
    const firstRow = screen.getByText(/Candidate answered the request/i).closest('button')!
    await user.click(firstRow)
    expect(screen.getByText('The capital of France is Paris.')).toBeInTheDocument()
    expect(screen.getByText('Paris is the capital of France.')).toBeInTheDocument()
    // downgrade column labels
    expect(screen.getByText(/Original model/i)).toBeInTheDocument()
    expect(screen.getByText(/Candidate · tier-mid/i)).toBeInTheDocument()
  })

  it('calls onClose when the close button is clicked', async () => {
    const user = userEvent.setup()
    const onClose = vi.fn()
    render(<EvalEvidenceModal {...baseProps} onClose={onClose} />)
    await user.click(screen.getByRole('button', { name: /Close evaluation details/i }))
    expect(onClose).toHaveBeenCalled()
  })

  it('shows response content without its JSON envelope in detection evidence', async () => {
    const user = userEvent.setup()
    render(
      <DetectionEvidenceButton
        feature="summarizer"
        evidence={{
          kind: 'sibling_output_similarity',
          samples: [{
            trace_id: 'abcdef1234567890',
            similarity: 0.9,
            siblings: [{ output: JSON.stringify({ messages: [{ role: 'assistant', content: 'Plain response text.' }] }) }],
          }],
        }}
      />,
    )

    await user.click(screen.getByRole('button', { name: /View 1 detection sample/i }))
    await user.click(screen.getByText(/90% similar/i))

    expect(screen.getByText('Plain response text.')).toBeInTheDocument()
    expect(screen.queryByText(/\"role\"/)).not.toBeInTheDocument()
  })
})
