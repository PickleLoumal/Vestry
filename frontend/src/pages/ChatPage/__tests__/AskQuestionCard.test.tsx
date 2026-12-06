import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { MaterializedToolEvidenceSchema } from '@vestry/runtime-contracts'
import { describe, expect, it, vi } from 'vitest'
import { ASK_USER_QUESTION_SKIPPED_ANSWER, AskQuestionCard } from '../AskQuestionCard'
import type { ToolPermissionState } from '../types'
import { ToolActivityRow } from '../ThinkingBlock'

vi.mock('@/hooks/useReportingCurrency', () => ({
  useReportingCurrency: () => ({ currency: 'HKD' }),
}))

const basePermission = (): ToolPermissionState => ({
  callId: 'c1',
  toolName: 'ask_user_question',
  arguments: {
    questions: [
      {
        header: 'Account',
        question: 'Which account?',
        multiSelect: false,
        options: [
          { label: 'Checking', description: 'Main' },
          { label: 'Savings', description: 'Reserve' },
        ],
      },
    ],
  },
  decision: 'ask',
  status: 'pending',
})

const questionEvidence = MaterializedToolEvidenceSchema.parse({
  model_ref: 'v179',
  handle: {
    alias: `e_${'a'.repeat(20)}`,
    evidence_id: 'ev_gap',
    display_value: '89,672.96 HKD',
  },
  item: {
    evidence_id: 'ev_gap',
    origin_run_id: 'run-question',
    origin_call_id: 'call-gap',
    tool_name: 'analysis_exec',
    source: 'calc',
    kind: 'calculation',
    label: 'Savings gap',
    display_value: '89,672.96 HKD',
    source_revision: 'ledger:42',
    locator: 'savings.gap',
    captured_at: null,
    confidence: 1,
    source_span_ids: ['es_gap'],
    metadata: {},
  },
})

const evidencePermission = (): ToolPermissionState => ({
  ...basePermission(),
  arguments: {
    questions: [
      {
        question_id: 'timeframe',
        header: 'Timeframe',
        question: 'Close the [89,672.96 HKD](value:v179) gap?',
        options: [
          {
            label: 'Save [89,672.96 HKD](value:v179)',
            description: 'Gap: [value:v179] [cite:v179]',
          },
          { label: 'Later', description: 'Wait' },
        ],
      },
    ],
  },
})

const twoQuestionPermission = (): ToolPermissionState => ({
  ...basePermission(),
  arguments: {
    questions: [
      {
        header: 'Account',
        question: 'Which account?',
        multiSelect: false,
        options: [
          { label: 'Checking', description: 'Main' },
          { label: 'Savings', description: 'Reserve' },
        ],
      },
      {
        header: 'Category',
        question: 'Which category?',
        multiSelect: false,
        options: [
          { label: 'Food', description: 'Meals' },
          { label: 'Travel', description: 'Trips' },
        ],
      },
    ],
  },
})

describe('AskQuestionCard', () => {
  it('renders question, option and description evidence without changing submitted identifiers', async () => {
    const onSubmit = vi.fn()
    const onCancel = vi.fn()
    const permission = evidencePermission()
    const { container } = render(
      <AskQuestionCard
        permission={permission}
        liveEvidence={[questionEvidence]}
        onSubmit={onSubmit}
        onCancel={onCancel}
      />
    )
    expect(container).not.toHaveTextContent('value:v179')
    expect(container).not.toHaveTextContent('cite:v179')
    expect(container.querySelectorAll('[data-evidence-id="ev_gap"]')).toHaveLength(3)
    const option = screen.getAllByRole('radio')[0]
    const optionLabel = option.closest('label')
    if (!optionLabel) throw new Error('Missing option label')
    const optionEvidence = within(optionLabel).getAllByRole('button')[0]
    fireEvent.click(optionEvidence)
    expect(screen.getByRole('dialog', { name: 'Evidence for Savings gap' })).toBeVisible()
    expect(option).not.toBeChecked()
    fireEvent.keyDown(screen.getByRole('dialog', { name: 'Evidence for Savings gap' }), {
      key: 'Escape',
    })
    expect(onCancel).not.toHaveBeenCalled()
    fireEvent.click(option)
    fireEvent.click(screen.getByRole('button', { name: /Continue/i }))
    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith({
        timeframe: 'Save [89,672.96 HKD](value:v179)',
      })
    )
    expect(permission.arguments).toEqual(evidencePermission().arguments)
  })

  it('hydrates evidence arriving after the question and renders answered history with the same inspector', () => {
    const permission = evidencePermission()
    const { container, rerender } = render(<AskQuestionCard permission={permission} />)
    expect(container).not.toHaveTextContent('value:v179')
    expect(container.querySelector('[data-evidence-id]')).toBeNull()
    rerender(<AskQuestionCard permission={permission} liveEvidence={[questionEvidence]} />)
    expect(container.querySelectorAll('[data-evidence-id="ev_gap"]')).toHaveLength(3)
    rerender(
      <AskQuestionCard
        permission={{
          ...permission,
          status: 'allowed',
          arguments: {
            ...permission.arguments,
            answers: { timeframe: 'Save [89,672.96 HKD](value:v179)' },
          },
        }}
        liveEvidence={[questionEvidence]}
      />
    )
    expect(screen.getByRole('region', { name: 'Answers' })).not.toHaveTextContent('value:v179')
    expect(container.querySelectorAll('[data-evidence-id="ev_gap"]')).toHaveLength(2)
  })

  it('renders evidence in the expanded question and its answer', () => {
    render(
      <ToolActivityRow
        liveEvidence={[questionEvidence]}
        step={{
          type: 'log',
          agent: 'orchestrator',
          action: 'Completed Clarification',
          metadata: {
            tool: 'ask_user_question',
            status: 'success',
            arguments: {
              ...evidencePermission().arguments,
              answers: { timeframe: 'Save [89,672.96 HKD](value:v179)' },
            },
          },
        }}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'Answered 1 question' }))
    for (const role of ['term', 'definition']) {
      const entry = screen.getByRole(role)
      expect(entry).not.toHaveTextContent('value:v179')
      expect(entry.querySelector('[data-evidence-id="ev_gap"]')).toHaveTextContent('89,672.96 HKD')
    }
  })

  it('submits new question payloads by stable question_id', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    const permission: ToolPermissionState = {
      ...basePermission(),
      arguments: {
        request_id: 'request-1',
        questions: [
          {
            question_id: 'question-account',
            header: 'Account',
            question: 'Which account?',
            multiSelect: false,
            options: [
              { label: 'Checking', description: 'Main' },
              { label: 'Savings', description: 'Reserve' },
            ],
          },
        ],
      },
    }

    render(<AskQuestionCard permission={permission} onSubmit={onSubmit} onCancel={vi.fn()} />)

    fireEvent.click(screen.getByRole('radio', { name: /Checking/i }))
    fireEvent.click(screen.getByRole('button', { name: /Continue/i }))

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'question-account': 'Checking' })
    })
    expect(permission.arguments.request_id).toBe('request-1')
  })

  it('submits selected option as answer keyed by question text', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    const onCancel = vi.fn()

    render(
      <AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={onCancel} />
    )

    fireEvent.click(screen.getByRole('radio', { name: /Checking/i }))
    fireEvent.click(screen.getByRole('button', { name: /Continue/i }))

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'Which account?': 'Checking' })
    })
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('submits Skip as an explicit answer instead of denying the question tool', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    const onSkip = vi.fn().mockResolvedValue(undefined)
    const onCancel = vi.fn()

    render(
      <AskQuestionCard
        permission={basePermission()}
        onSubmit={onSubmit}
        onSkip={onSkip}
        onCancel={onCancel}
      />
    )

    fireEvent.click(screen.getByRole('button', { name: /Skip/i }))

    await waitFor(() => {
      expect(onSkip).toHaveBeenCalledWith({
        'Which account?': ASK_USER_QUESTION_SKIPPED_ANSWER,
      })
    })
    expect(onCancel).not.toHaveBeenCalled()
  })

  it('advances to the next question after picking a single-select option when more questions exist', () => {
    render(
      <AskQuestionCard permission={twoQuestionPermission()} onSubmit={vi.fn()} onCancel={vi.fn()} />
    )

    expect(screen.getByText('1 of 2')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: /Checking/i }))
    expect(screen.getByText('2 of 2')).toBeInTheDocument()
    expect(screen.getByText('Which category?')).toBeInTheDocument()
  })

  it('clears single-select when clicking the active option again', () => {
    const onSubmit = vi.fn()

    render(<AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />)

    const checking = screen.getByRole('radio', { name: /Checking/i })
    fireEvent.click(checking)
    fireEvent.click(checking)

    expect(screen.getByRole('button', { name: /Continue/i })).toBeDisabled()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('submits inline Other text without a second input row', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)

    render(<AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />)

    const otherField = screen.getByPlaceholderText(/Other/i)
    fireEvent.focus(otherField)
    fireEvent.change(otherField, { target: { value: 'Brokerage' } })
    fireEvent.click(screen.getByRole('button', { name: /Continue/i }))

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'Which account?': 'Brokerage' })
    })
    expect(document.querySelectorAll('input[type="text"]')).toHaveLength(1)
  })

  it('submits Other answer when pressing Enter in the custom text field', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)

    render(<AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />)

    const otherField = screen.getByPlaceholderText(/Other/i)
    fireEvent.focus(otherField)
    fireEvent.change(otherField, { target: { value: 'Cash' } })
    fireEvent.keyDown(otherField, { key: 'Enter', bubbles: true })

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'Which account?': 'Cash' })
    })
  })

  it('advances after pressing Enter on a custom answer before the final question', () => {
    const onSubmit = vi.fn()

    render(
      <AskQuestionCard
        permission={twoQuestionPermission()}
        onSubmit={onSubmit}
        onCancel={vi.fn()}
      />
    )

    const otherField = screen.getByPlaceholderText(/Other/i)
    fireEvent.focus(otherField)
    fireEvent.change(otherField, { target: { value: 'Brokerage' } })
    fireEvent.keyDown(otherField, { key: 'Enter', bubbles: true })

    expect(screen.getByText('2 of 2')).toBeInTheDocument()
    expect(screen.getByText('Which category?')).toBeInTheDocument()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('continues from a custom answer and submits all answers only when complete', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)
    render(
      <AskQuestionCard
        permission={twoQuestionPermission()}
        onSubmit={onSubmit}
        onCancel={vi.fn()}
      />
    )

    const otherField = screen.getByPlaceholderText(/Other/i)
    fireEvent.focus(otherField)
    fireEvent.change(otherField, { target: { value: '555' } })
    const continueButton = screen.getByRole('button', { name: /Continue/i })
    expect(continueButton).toBeEnabled()
    fireEvent.click(continueButton)
    expect(screen.getByText('Which category?')).toBeInTheDocument()
    expect(continueButton).toBeDisabled()
    expect(onSubmit).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('radio', { name: /Food/i }))
    fireEvent.click(continueButton)
    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'Which account?': '555', 'Which category?': 'Food' })
    })
  })

  it('shows invalid payload message when questions are missing', () => {
    const bad: ToolPermissionState = {
      ...basePermission(),
      arguments: {},
    }
    render(<AskQuestionCard permission={bad} onSubmit={vi.fn()} onCancel={vi.fn()} />)
    expect(screen.getByText(/Invalid clarification payload/i)).toBeInTheDocument()
  })

  it('shows option descriptions inline and reveals overflowing text on hover', async () => {
    render(<AskQuestionCard permission={basePermission()} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    expect(screen.getByText('Questions')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'questions' })).toHaveClass(
      'rounded-[20px]',
      'px-4',
      'py-3'
    )
    expect(screen.getByTestId('ask-question-actions')).toHaveClass('ml-auto', 'w-fit')
    expect(screen.getByText('Account')).toHaveClass('vestry-type-small', 'text-[12px]')
    expect(screen.getByText('Checking').parentElement?.parentElement).toHaveClass(
      'vestry-type-normal',
      'text-[14px]'
    )
    expect(screen.getByText('A')).toHaveClass('leading-none')
    expect(screen.getByText('A')).not.toHaveClass('-translate-y-px')
    const description = screen.getByText('Main')
    expect(description).toHaveClass('vestry-type-small', 'text-[12px]')
    Object.defineProperties(description, {
      clientWidth: { configurable: true, value: 80 },
      scrollWidth: { configurable: true, value: 160 },
    })

    fireEvent.pointerEnter(description)
    fireEvent.mouseEnter(description)

    expect(description).toHaveClass(
      '[mask-image:linear-gradient(to_right,#000_calc(100%_-_20px),transparent)]'
    )
    expect(await screen.findByRole('tooltip')).toHaveTextContent('Main')
    expect(description.closest('label')?.querySelector('svg')).toBeNull()
  })

  it('renders answered questions as a read-only summary after resolution', () => {
    const answeredPermission: ToolPermissionState = {
      ...basePermission(),
      decision: 'allow',
      status: 'allowed',
      arguments: {
        questions: [
          {
            header: 'Account',
            question: 'Which account?',
            multiSelect: false,
            options: [
              { label: 'Checking', description: 'Main' },
              { label: 'Savings', description: 'Reserve' },
            ],
          },
        ],
        answers: {
          'Which account?': 'Checking',
        },
      },
    }

    render(<AskQuestionCard permission={answeredPermission} />)

    expect(screen.getByRole('region', { name: 'Answers' })).toBeInTheDocument()
    expect(screen.getByText('Which account?')).toBeInTheDocument()
    expect(screen.getByText('Checking')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Continue/i })).not.toBeInTheDocument()
  })

  it('reads history answers by question_id first and falls back to legacy question text', () => {
    const answeredPermission: ToolPermissionState = {
      ...basePermission(),
      decision: 'allow',
      status: 'allowed',
      arguments: {
        request_id: 'request-1',
        questions: [
          {
            question_id: 'question-account',
            header: 'Account',
            question: 'Which account?',
            multiSelect: false,
            options: [
              { label: 'Checking', description: 'Main' },
              { label: 'Savings', description: 'Reserve' },
            ],
          },
        ],
        answers: {
          'question-account': 'Savings',
          'Which account?': 'Checking',
        },
      },
    }

    render(<AskQuestionCard permission={answeredPermission} />)

    expect(screen.getByRole('region', { name: 'Answers' })).toBeInTheDocument()
    expect(screen.getByText('Savings')).toBeInTheDocument()
    expect(screen.queryByText('Checking')).not.toBeInTheDocument()
  })
})
