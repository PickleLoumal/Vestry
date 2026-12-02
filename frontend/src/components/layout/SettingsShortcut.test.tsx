import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useLocation } from 'react-router'
import { describe, expect, it } from 'vitest'
import { SettingsShortcut } from './SettingsShortcut'

function LocationProbe() {
  const location = useLocation()
  return <output data-testid="location">{location.pathname}</output>
}

function showShortcut(path = '/overview') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <SettingsShortcut />
      <LocationProbe />
      <input aria-label="Chat message" />
    </MemoryRouter>
  )
}

describe('SettingsShortcut', () => {
  it.each([{ metaKey: true }, { ctrlKey: true }])('opens Settings with %o + comma', (modifier) => {
    showShortcut()
    const event = new KeyboardEvent('keydown', { key: ',', ...modifier, cancelable: true })
    fireEvent(window, event)
    expect(event.defaultPrevented).toBe(true)
    expect(screen.getByTestId('location')).toHaveTextContent('/settings/profile')
  })

  it('works from another settings page while an input is focused', () => {
    showShortcut('/settings/plan-usage')
    const input = screen.getByRole('textbox', { name: 'Chat message' })
    input.focus()
    fireEvent.keyDown(input, { key: ',', metaKey: true })
    expect(screen.getByTestId('location')).toHaveTextContent('/settings/profile')
  })

  it('ignores plain comma, other modifiers, composition, repeats and handled events', () => {
    showShortcut()
    for (const modifier of [
      {},
      { metaKey: true, shiftKey: true },
      { metaKey: true, altKey: true },
      { metaKey: true, repeat: true },
      { metaKey: true, isComposing: true },
    ]) {
      fireEvent.keyDown(window, { key: ',', ...modifier })
      expect(screen.getByTestId('location')).toHaveTextContent('/overview')
    }
    const handled = new KeyboardEvent('keydown', { key: ',', metaKey: true, cancelable: true })
    handled.preventDefault()
    fireEvent(window, handled)
    expect(screen.getByTestId('location')).toHaveTextContent('/overview')
  })
})
