import { Home03Icon } from '@hugeicons/core-free-icons'
import { render, screen } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

import { WorkspaceTabStrip } from './WorkspaceTabStrip'

it('keeps only rendered tab controls out of the draggable titlebar remainder', () => {
  const { container } = render(
    <WorkspaceTabStrip
      activeTabId="overview"
      tabs={[
        {
          href: '/quant',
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
