import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { AskQuestionCard } from '../AskQuestionCard'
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

describe('AskQuestionCard', () => {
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
})
