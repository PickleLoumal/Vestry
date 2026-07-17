import type { FactRow } from '@/shared/api/streaming'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { ASK_USER_QUESTION_SKIPPED_ANSWER, AskQuestionCard } from '../AskQuestionCard'
import type { ToolPermissionState } from '../types'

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

const fact = (id: string, displayValue: string): FactRow => ({
  id,
  source: 'quant',
  kind: 'metric',
  label: 'Budget diagnostic',
  display_value: displayValue,
  query_timestamp: '2026-05-09T13:00:00Z',
  fact_scope: 'user_financial',
})

describe('AskQuestionCard', () => {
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
      <AskQuestionCard
        permission={twoQuestionPermission()}
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
      />
    )

    expect(screen.getByText('1 of 2')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('radio', { name: /Checking/i }))
    expect(screen.getByText('2 of 2')).toBeInTheDocument()
    expect(screen.getByText('Which category?')).toBeInTheDocument()
  })

  it('clears single-select when clicking the active option again', () => {
    const onSubmit = vi.fn()

    render(
      <AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />
    )

    const checking = screen.getByRole('radio', { name: /Checking/i })
    fireEvent.click(checking)
    fireEvent.click(checking)

    expect(screen.getByRole('button', { name: /Continue/i })).toBeDisabled()
    expect(onSubmit).not.toHaveBeenCalled()
  })

  it('submits inline Other text without a second input row', async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined)

    render(
      <AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />
    )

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

    render(
      <AskQuestionCard permission={basePermission()} onSubmit={onSubmit} onCancel={vi.fn()} />
    )

    const otherField = screen.getByPlaceholderText(/Other/i)
    fireEvent.focus(otherField)
    fireEvent.change(otherField, { target: { value: 'Cash' } })
    fireEvent.keyDown(otherField, { key: 'Enter', bubbles: true })

    await waitFor(() => {
      expect(onSubmit).toHaveBeenCalledWith({ 'Which account?': 'Cash' })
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

  it('renders fact references inside question option labels and descriptions', () => {
    const permission: ToolPermissionState = {
      ...basePermission(),
      arguments: {
        questions: [
          {
            header: 'Budget',
            question: 'Which monthly cap should we use? [ref:q_011]',
            multiSelect: false,
            options: [
              { label: 'Steady [ref:q_012]', description: 'Based on average spending.' },
              { label: 'Balanced', description: 'Matches average income [ref:q_011].' },
            ],
          },
        ],
      },
    }

    render(
      <AskQuestionCard
        permission={permission}
        facts={[fact('q_011', '25,000 HKD'), fact('q_012', '31,000 HKD')]}
        onSubmit={vi.fn()}
        onCancel={vi.fn()}
      />
    )

    expect(screen.getAllByText('25,000 HKD').length).toBeGreaterThan(0)
    expect(screen.getAllByText('31,000 HKD').length).toBeGreaterThan(0)
    expect(screen.queryByText(/\[ref:q_011\]/)).not.toBeInTheDocument()
    expect(screen.queryByText(/\[ref:q_012\]/)).not.toBeInTheDocument()
  })

  it('shows option descriptions inline and reveals overflowing text on hover', () => {
    render(<AskQuestionCard permission={basePermission()} onSubmit={vi.fn()} onCancel={vi.fn()} />)

    expect(screen.getByText('Questions')).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'questions' })).toHaveClass(
      'rounded-t-[20px]',
      'px-4',
      'py-3'
    )
    const description = screen.getByText('Main')
    Object.defineProperties(description, {
      clientWidth: { configurable: true, value: 80 },
      scrollWidth: { configurable: true, value: 160 },
    })

    fireEvent.mouseEnter(description)

    expect(description).toHaveClass(
      '[mask-image:linear-gradient(to_right,#000_calc(100%_-_20px),transparent)]'
    )
    expect(screen.getByRole('tooltip')).toHaveTextContent('Main')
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
