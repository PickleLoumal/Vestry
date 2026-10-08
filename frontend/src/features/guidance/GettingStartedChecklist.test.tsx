import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter, useLocation } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'

import { GettingStartedChecklist } from './GettingStartedChecklist'

function renderChecklist(children?: ReactNode, userId = 'test-user') {
  return render(
    <MemoryRouter initialEntries={['/goals']}>
      <GettingStartedChecklist userId={userId} />
      {children}
    </MemoryRouter>
  )
}

function CurrentLocation() {
  const location = useLocation()
  return <output aria-label="Current location">{`${location.pathname}${location.search}`}</output>
}

describe('GettingStartedChecklist', () => {
  beforeEach(() => {
    const values = new Map<string, string>()
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      value: {
        getItem: (key: string) => values.get(key) ?? null,
        setItem: (key: string, value: string) => values.set(key, value),
      },
    })
  })

  it('updates progress when a checklist item is completed', () => {
    renderChecklist()

    fireEvent.click(screen.getByRole('button', { name: 'Set your first budget' }))

    expect(screen.getByText('1/4 steps completed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Set your first budget' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
  })

  it('collapses and restores the task list', async () => {
    renderChecklist()

    fireEvent.click(screen.getByRole('button', { name: 'Collapse getting started checklist' }))
    await waitFor(() => {
      expect(screen.queryByRole('list', { name: 'Vestry setup checklist' })).not.toBeInTheDocument()
    })

    fireEvent.click(screen.getByRole('button', { name: 'Expand getting started checklist' }))
    expect(screen.getByRole('list', { name: 'Vestry setup checklist' })).toBeInTheDocument()
  })

  it('shows a navigable preview when a task is hovered', () => {
    renderChecklist(<CurrentLocation />)

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Set your first budget' }))

    expect(
      screen.getByRole('complementary', { name: 'Set your first budget preview' })
    ).toBeInTheDocument()
    const promptLink = screen.getByRole('link', { name: 'Plan my budget' })
    const href = promptLink.getAttribute('href')
    expect(href).not.toBeNull()

    const destination = new URL(href as string, 'http://localhost')
    expect(destination.pathname).toBe('/chat')
    expect(destination.searchParams.get('new')).toBe('1')
    expect(destination.searchParams.get('prefill')).toContain('set my first monthly budget')

    fireEvent.click(promptLink)
    expect(screen.getByRole('status', { name: 'Current location' })).toHaveTextContent(
      '/chat?new=1&prefill='
    )
  })

  it('does not show a preview for a completed task', () => {
    renderChecklist()
    const task = screen.getByRole('button', { name: 'Set your first budget' })

    fireEvent.click(task)
    fireEvent.mouseEnter(task)

    expect(
      screen.queryByRole('complementary', { name: 'Set your first budget preview' })
    ).not.toBeInTheDocument()
  })

  it('starts goal creation in a fresh chat and persists the goal step', () => {
    const { unmount } = renderChecklist(<CurrentLocation />)

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Create your first goal' }))
    const promptLink = screen.getByRole('link', { name: 'Create a goal' })
    const destination = new URL(promptLink.getAttribute('href') as string, 'http://localhost')
    expect(destination.pathname).toBe('/chat')
    expect(destination.searchParams.get('new')).toBe('1')
    expect(destination.searchParams.get('prefill')).toContain('create my first financial goal')
    expect(destination.searchParams.get('prefill')).toContain('goal proposal for my approval')

    fireEvent.click(promptLink)
    expect(screen.getByRole('status', { name: 'Current location' })).toHaveTextContent(
      '/chat?new=1&prefill='
    )
    unmount()
    renderChecklist()

    expect(screen.getByText('1/4 steps completed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Create your first goal' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
  })

  it('preserves other completed steps without counting the replaced analysis step as a goal', () => {
    window.localStorage.setItem(
      'vestry_getting_started_v2:test-user',
      JSON.stringify({
        completedItems: ['Set your first budget', 'Get your first analysis'],
        dismissed: false,
      })
    )

    renderChecklist()

    expect(screen.getByText('1/4 steps completed')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Set your first budget' })).toHaveAttribute(
      'aria-pressed',
      'true'
    )
    expect(screen.getByRole('button', { name: 'Create your first goal' })).toHaveAttribute(
      'aria-pressed',
      'false'
    )
  })

  it('persists Skip and dismisses the checklist', () => {
    renderChecklist()

    fireEvent.click(screen.getByRole('button', { name: 'Skip' }))

    expect(screen.queryByText('Getting Started')).not.toBeInTheDocument()
    expect(
      JSON.parse(window.localStorage.getItem('vestry_getting_started_v2:test-user') ?? '')
    ).toEqual({
      completedItems: [],
      dismissed: true,
    })
  })

  it('does not inherit dismissal from another user on the same app installation', () => {
    window.localStorage.setItem(
      'vestry_getting_started_v2:other-user',
      JSON.stringify({ completedItems: [], dismissed: true })
    )

    renderChecklist()

    expect(screen.getByText('Getting Started')).toBeInTheDocument()
  })

  it('closes the final task preview when Skip is hovered', () => {
    renderChecklist()
    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Create your first goal' }))
    expect(
      screen.getByRole('complementary', { name: 'Create your first goal preview' })
    ).toBeInTheDocument()

    fireEvent.mouseEnter(screen.getByRole('button', { name: 'Skip' }))

    expect(
      screen.queryByRole('complementary', { name: 'Create your first goal preview' })
    ).not.toBeInTheDocument()
  })
})
