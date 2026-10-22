import { act, cleanup, fireEvent, render } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { DesktopThemeBridge } from './DesktopThemeBridge'
import { DesktopWorkspaceBridge } from './DesktopWorkspaceBridge'

vi.mock('next-themes', () => ({ useTheme: () => ({ theme: 'dark', resolvedTheme: 'dark' }) }))
vi.mock('@/contexts/UserAuthContext', () => ({ useUserAuth: () => ({ me: { id: 'user-a' } }) }))

beforeEach(() => {
  localStorage.clear()
  window.vestryDesktop = {
    setThemeSource: vi.fn().mockResolvedValue(undefined),
    setWorkspaceBackground: vi.fn().mockResolvedValue(undefined),
    reportBootstrap: vi.fn().mockResolvedValue(undefined),
  } as never
  document.documentElement.style.setProperty('--shell', '#141414')
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  window.vestryDesktop = undefined
})

it('publishes actual theme background and bootstrap only after the paint opportunity', () => {
  const frames: FrameRequestCallback[] = []
  vi.spyOn(window, 'requestAnimationFrame').mockImplementation((callback) => {
    frames.push(callback)
    return frames.length
  })
  render(<DesktopThemeBridge />)
  expect(window.vestryDesktop?.reportBootstrap).not.toHaveBeenCalled()
  act(() => {
    frames.shift()?.(0)
  })
  expect(window.vestryDesktop?.reportBootstrap).not.toHaveBeenCalled()
  act(() => {
    frames.shift()?.(16)
  })
  expect(window.vestryDesktop?.setWorkspaceBackground).toHaveBeenCalledWith('#141414')
  expect(window.vestryDesktop?.reportBootstrap).toHaveBeenCalledOnce()
})

it('stores only control identity and restores focus without changing its value', () => {
  vi.spyOn(HTMLElement.prototype, 'getClientRects').mockReturnValue([{}] as never)
  const first = render(
    <MemoryRouter initialEntries={['/chat?session=abc']}>
      <DesktopWorkspaceBridge />
      <input id="draft" defaultValue="private draft" />
    </MemoryRouter>
  )
  const input = first.container.querySelector('input')!
  fireEvent.focusIn(input)
  const saved = localStorage.getItem('vestry:desktop-focus:user-a')!
  expect(saved).not.toContain('private draft')
  first.unmount()
  const second = render(
    <MemoryRouter initialEntries={['/chat?session=abc']}>
      <DesktopWorkspaceBridge />
      <input id="draft" defaultValue="current draft" />
    </MemoryRouter>
  )
  expect(document.activeElement).toBe(second.container.querySelector('input'))
  expect(second.container.querySelector('input')?.value).toBe('current draft')
})

it('does not steal focus on a different route or after the user starts interacting', async () => {
  localStorage.setItem(
    'vestry:desktop-focus:user-a',
    JSON.stringify({ route: '/chat', selector: '#later' })
  )
  const view = render(
    <MemoryRouter initialEntries={['/chat']}>
      <DesktopWorkspaceBridge />
      <div />
    </MemoryRouter>
  )
  fireEvent.pointerDown(document.body)
  const input = document.createElement('input')
  input.id = 'later'
  view.container.append(input)
  await act(async () => {})
  expect(document.activeElement).not.toBe(input)
})
