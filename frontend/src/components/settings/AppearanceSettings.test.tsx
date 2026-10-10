import { act, fireEvent, render, screen } from '@testing-library/react'
import { ThemeProvider } from 'next-themes'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { AppearanceSettings } from './AppearanceSettings'

let dark = false
let listeners: Set<(event: { matches: boolean }) => void>

beforeEach(() => {
  localStorage.clear()
  dark = false
  listeners = new Set()
  vi.stubGlobal(
    'matchMedia',
    vi.fn(() => ({
      get matches() {
        return dark
      },
      media: '(prefers-color-scheme: dark)',
      addListener: (listener: (event: { matches: boolean }) => void) => listeners.add(listener),
      removeListener: (listener: (event: { matches: boolean }) => void) =>
        listeners.delete(listener),
    }))
  )
})

afterEach(() => {
  vi.unstubAllGlobals()
  document.documentElement.className = ''
  document.documentElement.style.colorScheme = ''
  localStorage.clear()
})

function mount() {
  return render(
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem>
      <AppearanceSettings />
    </ThemeProvider>
  )
}

function openOptions() {
  fireEvent.click(screen.getByRole('button', { name: /Appearance/ }))
}

function choose(name: string) {
  if (!screen.queryByRole('button', { name, exact: true })) openOptions()
  fireEvent.click(screen.getByRole('button', { name, exact: true }))
}

function changeSystem(matches: boolean) {
  act(() => {
    dark = matches
    for (const listener of listeners) listener({ matches })
  })
}

it('follows OS changes and stops following when the user chooses a mode', () => {
  const view = mount()
  openOptions()
  expect(screen.getByRole('button', { name: 'System', exact: true })).toHaveAttribute('aria-pressed', 'true')
  changeSystem(true)
  expect(document.documentElement).toHaveClass('dark')
  expect(document.documentElement.style.colorScheme).toBe('dark')
  choose('Light')
  expect(document.documentElement).toHaveClass('light')
  changeSystem(false)
  changeSystem(true)
  expect(document.documentElement).toHaveClass('light')
  choose('System')
  expect(document.documentElement).toHaveClass('dark')
  view.unmount()
  expect(listeners.size).toBe(0)
})

it('persists manual choice across remounts and synchronizes storage changes', () => {
  const view = mount()
  choose('Dark')
  expect(localStorage.getItem('theme')).toBe('dark')
  view.unmount()
  mount()
  openOptions()
  expect(screen.getByRole('button', { name: 'Dark', exact: true })).toHaveAttribute('aria-pressed', 'true')
  act(() => window.dispatchEvent(new StorageEvent('storage', { key: 'theme', newValue: 'light' })))
  expect(document.documentElement).toHaveClass('light')
  expect(screen.getByRole('button', { name: 'Light', exact: true })).toHaveAttribute('aria-pressed', 'true')
})

it('opens the L2 options and returns focus without changing the theme', () => {
  mount()
  const trigger = screen.getByRole('button', { name: /Appearance/ })
  expect(screen.queryByLabelText('Appearance options')).not.toBeInTheDocument()
  fireEvent.keyDown(trigger, { key: 'ArrowRight' })
  const panel = screen.getByLabelText('Appearance options')
  for (const label of ['Light', 'Dark', 'System']) {
    expect(screen.getByRole('button', { name: label, exact: true }).querySelector('svg')).not.toBeNull()
  }
  fireEvent.keyDown(panel, { key: 'ArrowLeft' })
  expect(screen.queryByLabelText('Appearance options')).not.toBeInTheDocument()
  expect(trigger).toHaveFocus()
  expect(document.documentElement).toHaveClass('light')
})
