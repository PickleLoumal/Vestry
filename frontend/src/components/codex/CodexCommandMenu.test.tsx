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

    expect(screen.getByRole('listbox', { name: 'Commands' })).toHaveClass(
      'rounded-[20px]',
      'border-transparent',
      'p-1'
    )
    expect(screen.getByRole('option', { name: /Cloud for Vestry/ })).toHaveAttribute(
      'aria-selected',
      'true'
    )
    expect(screen.getByRole('option', { name: /Cloud for Vestry/ })).toHaveClass(
      'rounded-2xl',
      'bg-zinc-100/90'
    )
    expect(screen.getByText('Run this chat in the cloud')).toHaveClass(
      'tracking-normal',
      'text-inherit'
    )
    expect(screen.getByRole('option', { name: 'New chat' })).toBeDisabled()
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
