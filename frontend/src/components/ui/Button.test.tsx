import { fireEvent, render, screen } from '@testing-library/react'
import { createRef } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { Button } from './Button'

describe('shared action button semantics', () => {
  it('preserves submit behavior, forwarded refs and disabled protection', () => {
    const submit = vi.fn((event) => event.preventDefault())
    const ref = createRef<HTMLButtonElement>()
    const { rerender } = render(
      <form onSubmit={submit}>
        <Button ref={ref} type="submit">
          Save
        </Button>
      </form>
    )
    expect(ref.current).toBe(screen.getByRole('button', { name: 'Save' }))
    fireEvent.click(ref.current!)
    expect(submit).toHaveBeenCalledTimes(1)
    rerender(
      <form onSubmit={submit}>
        <Button ref={ref} type="submit" disabled aria-busy>
          Save
        </Button>
      </form>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Save' }))
    expect(submit).toHaveBeenCalledTimes(1)
  })

  it('keeps asChild links as a single anchor with the child click handler', () => {
    const click = vi.fn((event) => event.preventDefault())
    render(
      <Button asChild>
        <a href="/accounts" onClick={click}>
          Accounts
        </a>
      </Button>
    )
    const link = screen.getByRole('link', { name: 'Accounts' })
    expect(link).toHaveAttribute('href', '/accounts')
    expect(screen.queryByRole('button')).not.toBeInTheDocument()
    fireEvent.click(link)
    expect(click).toHaveBeenCalledTimes(1)
  })
})
