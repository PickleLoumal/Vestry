import { CircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { CodexCommandMenu, CodexCommandMenuItem, CodexCommandMenuList } from './CodexCommandMenu'

describe('CodexCommandMenu', () => {
  it('renders the selected and disabled states used by composer autocomplete', () => {
    render(
      <CodexCommandMenu aria-label="Commands">
        <CodexCommandMenuList>
          <CodexCommandMenuItem
            icon={<HugeiconsIcon icon={CircleIcon} />}
            title="Cloud for Vestry"
            description="Run this chat in the cloud"
            descriptionClassName="tracking-normal text-inherit"
            selected
          />
          <CodexCommandMenuItem
            icon={<HugeiconsIcon icon={CircleIcon} />}
            title="New chat"
            disabled
          />
        </CodexCommandMenuList>
      </CodexCommandMenu>
    )

    expect(screen.getByRole('listbox', { name: 'Commands' })).toHaveClass('codex-command-menu')
    const selected = screen.getByRole('option', { name: /Cloud for Vestry/ })
    expect(selected).toHaveAttribute('aria-selected', 'true')
    expect(selected).toHaveAttribute('tabindex', '-1')
    expect(selected).toHaveClass('codex-command-menu-item')
    expect(screen.getByText('Run this chat in the cloud')).toHaveClass('codex-command-menu-detail')
    expect(screen.getByRole('option', { name: 'New chat' })).toBeDisabled()
  })

  it('scrolls keyboard selection into view but leaves pointer selection at its current position', () => {
    const scroll = vi.fn()
    const original = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: scroll })
    try {
      const view = render(<CodexCommandMenuItem icon={null} title="Account" selected scrollSelectedIntoView={false} />)
      expect(scroll).not.toHaveBeenCalled()
      view.rerender(<CodexCommandMenuItem icon={null} title="Account" selected scrollSelectedIntoView />)
      expect(scroll).toHaveBeenCalledExactlyOnceWith({ block: 'nearest' })
    } finally {
      if (original) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', original)
      else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
    }
  })

  it('keeps composer focus on pointer selection and still invokes the item', () => {
    const onClick = vi.fn()
    render(
      <CodexCommandMenu>
        <CodexCommandMenuItem
          icon={<HugeiconsIcon icon={CircleIcon} />}
          title="Cash"
          onClick={onClick}
        />
      </CodexCommandMenu>
    )

    const option = screen.getByRole('option', { name: 'Cash' })
    expect(fireEvent.mouseDown(option)).toBe(false)
    fireEvent.click(option)
    expect(onClick).toHaveBeenCalledOnce()
  })
})
