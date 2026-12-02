import { Home03Icon } from '@hugeicons/core-free-icons'
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { expect, it, vi } from 'vitest'

import { WorkspaceTabStrip } from './WorkspaceTabStrip'

it('keeps only rendered tab controls out of the draggable titlebar remainder', () => {
  const { container } = render(
    <WorkspaceTabStrip
      activeTabId="overview"
      tabs={[
        {
          href: '/overview',
          icon: Home03Icon,
          id: 'overview',
          label: 'Overview',
        },
      ]}
      onCloseTab={vi.fn(() => 'overview')}
      onCreateTab={vi.fn(() => 'overview')}
      onSelectTab={vi.fn()}
    />
  )

  const strip = container.querySelector('[data-workspace-tab-strip]')
  expect(strip).toHaveClass('electron-drag-region')
  expect(strip).not.toHaveClass('electron-no-drag')
  expect(screen.getByRole('tab', { name: 'Overview' })).toHaveClass('electron-no-drag')
  expect(screen.getByRole('button', { name: 'Close Overview tab' })).toHaveClass('electron-no-drag')
  expect(screen.getByRole('button', { name: 'New workspace tab' })).toHaveClass('electron-no-drag')
})

it('excludes an exiting tab from keyboard navigation and focuses the remaining tab', async () => {
  function Tabs() {
    const [tabs, setTabs] = useState([
      { id: 'first', label: 'First', href: '/overview', icon: Home03Icon },
      { id: 'second', label: 'Second', href: '/accounts', icon: Home03Icon },
    ])
    const [active, setActive] = useState('first')
    return (
      <WorkspaceTabStrip
        activeTabId={active}
        tabs={tabs}
        onCreateTab={() => 'second'}
        onSelectTab={(tab) => setActive(tab.id)}
        onCloseTab={(tab) => {
          setTabs((current) => current.filter((candidate) => candidate.id !== tab.id))
          setActive('second')
          return 'second'
        }}
      />
    )
  }
  render(<Tabs />)
  const first = screen.getByRole('tab', { name: 'First' })
  act(() => first.focus())
  fireEvent.keyDown(first, { key: 'Delete' })
  expect(screen.queryByRole('tab', { name: 'First' })).not.toBeInTheDocument()
  await waitFor(() => expect(screen.getByRole('tab', { name: 'Second' })).toHaveFocus())
  fireEvent.keyDown(screen.getByRole('tab', { name: 'Second' }), { key: 'ArrowLeft' })
  await waitFor(() => expect(screen.getByRole('tab', { name: 'Second' })).toHaveFocus())
})
