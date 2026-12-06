import { fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useNavigate, useLocation } from 'react-router'
import { describe, expect, it } from 'vitest'
import {
  NavigationStateProvider,
  useNavigationState,
} from './NavigationState'
import { useWorkspaceTabs } from './useWorkspaceTabs'

function Draft() {
  const [draft, setDraft] = useNavigationState('draft', '')
  return <input aria-label="Draft" value={draft} onChange={(event) => setDraft(event.target.value)} />
}

function Workspace() {
  const tabs = useWorkspaceTabs()
  const navigate = useNavigate()
  const location = useLocation()
  if (location.pathname.startsWith('/settings/')) {
    const origin = tabs.tabs.find((tab) => tab.id === tabs.activeTabId)?.lastAppLocation
    return (
      <>
        <output data-testid="origin">{JSON.stringify(origin)}</output>
        <button type="button" onClick={() => navigate('/settings/general')}>General</button>
        <button type="button" onClick={() => navigate(origin?.href ?? '/chat', { state: origin?.state })}>Back</button>
      </>
    )
  }
  return (
    <>
      <Draft />
      <output data-testid="tabs">{tabs.tabs.map((tab) => tab.id).join(',')}</output>
      <button type="button" onClick={() => tabs.createTab()}>
        New tab
      </button>
      <button type="button" onClick={() => navigate('/settings/profile')}>
        Settings
      </button>
    </>
  )
}
function Harness({ scope = 'user-a' }: { scope?: string }) {
  return (
    <MemoryRouter
      initialEntries={[
        {
          pathname: '/transactions',
          search: '?account_id=one',
          hash: '#entry',
          state: { marker: 'source' },
        },
      ]}
    >
      <NavigationStateProvider key={scope}>
        <Routes>
          <Route path="*" element={<Workspace />} />
        </Routes>
      </NavigationStateProvider>
    </MemoryRouter>
  )
}

describe('navigation state lifetime', () => {
  it('preserves source URL and state through settings subpage navigation', () => {
    render(<Harness />)
    fireEvent.click(screen.getByText('Settings'))
    fireEvent.click(screen.getByText('General'))
    const origin = JSON.parse(screen.getByTestId('origin').textContent ?? '{}')
    expect(origin).toMatchObject({
      href: '/transactions?account_id=one#entry',
      state: { marker: 'source' },
    })
    fireEvent.click(screen.getByText('Back'))
    expect(screen.getByLabelText('Draft')).toBeInTheDocument()
  })

  it('preserves workspace tabs and drafts without keeping their page mounted', () => {
    render(<Harness />)
    fireEvent.click(screen.getByText('New tab'))
    const tabs = screen.getByTestId('tabs').textContent
    expect(tabs?.split(',')).toHaveLength(2)
    fireEvent.change(screen.getByLabelText('Draft'), { target: { value: 'unsaved' } })
    fireEvent.click(screen.getByText('Settings'))
    expect(screen.queryByLabelText('Draft')).not.toBeInTheDocument()
    fireEvent.click(screen.getByText('Back'))
    expect(screen.getByLabelText('Draft')).toHaveValue('unsaved')
    expect(screen.getByTestId('tabs').textContent).toBe(tabs)
  })

  it('discards retained drafts when the user boundary changes', () => {
    const view = render(<Harness />)
    fireEvent.change(screen.getByLabelText('Draft'), { target: { value: 'private' } })
    view.rerender(<Harness scope="user-b" />)
    expect(screen.getByLabelText('Draft')).toHaveValue('')
  })
})
