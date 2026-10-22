import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import {
  forwardTransactionPillClick,
  transactionPillKey,
  TransactionPillMenuProvider,
  useTransactionPillMenu,
} from './TransactionPillMenu'

const preference = vi.hoisted(() => ({ reduced: false }))
vi.mock('framer-motion', async (original) => ({
  ...(await original<typeof import('framer-motion')>()),
  useReducedMotion: () => preference.reduced,
}))
beforeEach(() => {
  preference.reduced = false
})

function MenuBody({ id }: { id: string }) {
  return (
    <>
      <input aria-label={`Search ${id}`} />
      <Popover>
        <PopoverTrigger asChild>
          <button type="button">Nested {id}</button>
        </PopoverTrigger>
        <PopoverContent aria-label={`Nested menu ${id}`}>
          <input aria-label="Nested search" />
        </PopoverContent>
      </Popover>
    </>
  )
}
function Menus({
  rememberClose,
  hidden,
}: { rememberClose?: (close: () => void) => void; hidden?: string }) {
  const menu = useTransactionPillMenu()
  return (
    <>
      {['A', 'B', 'C']
        .filter((id) => id !== hidden)
        .map((id) => {
          const date = id === 'A' ? '2026-10-21' : '2026-10-20'
          const key = transactionPillKey(date, id, 'category')
          const target = menu.current?.key === key ? menu.current : null
          const trigger = (
            <button
              type="button"
              data-transaction-pill={key}
              onClick={(event) => {
                event.preventDefault()
                menu.request(date, id, 'category')
              }}
            >
              {id}
            </button>
          )
          if (!target) return <span key={id}>{trigger}</span>
          const close = () => menu.close(target.generation)
          if (id === 'A') rememberClose?.(close)
          return (
            <Popover
              key={id}
              open={!menu.closing}
              onOpenChange={(open) => {
                if (!open) close()
              }}
              motion={{
                onExitComplete: () => menu.exited(target.generation),
                onClickThrough: forwardTransactionPillClick,
              }}
            >
              <PopoverTrigger asChild>{trigger}</PopoverTrigger>
              <PopoverContent aria-label={`Menu ${id}`}>
                <MenuBody id={id} />
              </PopoverContent>
            </Popover>
          )
        })}
      <button type="button" onClick={() => menu.dismissDate('2026-10-21')}>
        Collapse day
      </button>
    </>
  )
}
function setup(rememberClose?: (close: () => void) => void) {
  return render(
    <TransactionPillMenuProvider>
      <Menus rememberClose={rememberClose} />
    </TransactionPillMenuProvider>
  )
}

describe('coordinated transaction pill menus', () => {
  it('closes on the same pill, retains the exit, ignores repeat opens during exit, and restores focus', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    expect(screen.getByRole('dialog', { name: 'Menu A' })).toBeInTheDocument()
    await act(() => new Promise((resolve) => setTimeout(resolve, 32)))
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    expect(document.querySelector('[data-pill-menu-phase="closing"]')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    await waitFor(() => expect(document.querySelector('[data-pill-menu-phase]')).toBeNull())
    expect(screen.getByRole('button', { name: 'A' })).toHaveFocus()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    expect(screen.getByRole('dialog', { name: 'Menu A' })).toBeInTheDocument()
  })

  it('hands off across days to the latest target only and ignores a stale save completion', async () => {
    let oldClose = () => {}
    setup((close) => {
      oldClose = close
    })
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    const completeOldSave = oldClose
    fireEvent.click(screen.getByRole('button', { name: 'B' }))
    fireEvent.click(screen.getByRole('button', { name: 'C' }))
    expect(screen.queryByRole('dialog', { name: 'Menu B' })).toBeNull()
    await screen.findByRole('dialog', { name: 'Menu C' })
    expect(document.querySelectorAll('[data-pill-menu-phase]')).toHaveLength(1)
    act(completeOldSave)
    expect(screen.getByRole('dialog', { name: 'Menu C' })).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Search C' })).toHaveFocus()
  })

  it('forwards a backdrop press only to a pill, and Escape closes the next menu', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    const target = screen.getByRole('button', { name: 'B' })
    Object.defineProperty(document, 'elementFromPoint', {
      configurable: true,
      value: vi.fn(() => target),
    })
    await act(() => new Promise((resolve) => setTimeout(resolve, 32)))
    const backdrop = document.querySelector('[data-pill-menu-backdrop]')!
    fireEvent.pointerDown(backdrop, { button: 0, clientX: 100, clientY: 100 })
    expect(backdrop).toBeInTheDocument()
    fireEvent.mouseDown(backdrop, { button: 0, clientX: 100, clientY: 100 })
    await screen.findByRole('dialog', { name: 'Menu B' })
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Search B' }), { key: 'Escape' })
    await waitFor(() => expect(document.querySelector('[data-pill-menu-phase]')).toBeNull())
    const unrelated = document.createElement('button')
    const click = vi.fn()
    unrelated.addEventListener('click', click)
    forwardTransactionPillClick(unrelated)
    expect(click).not.toHaveBeenCalled()
  })

  it('keeps click-through working with reduced motion', async () => {
    preference.reduced = true
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    const target = screen.getByRole('button', { name: 'B' })
    Object.defineProperty(document, 'elementFromPoint', {
      configurable: true,
      value: vi.fn(() => target),
    })
    fireEvent.mouseDown(document.querySelector('[data-pill-menu-backdrop]')!, { button: 0 })
    await screen.findByRole('dialog', { name: 'Menu B' })
    expect(document.querySelectorAll('[data-pill-menu-phase]')).toHaveLength(1)
  })

  it('recovers when a saved tag or refetch removes the active trigger', async () => {
    const view = setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    view.rerender(
      <TransactionPillMenuProvider>
        <Menus hidden="A" />
      </TransactionPillMenuProvider>
    )
    await waitFor(() => expect(document.querySelector('[data-pill-menu-phase]')).toBeNull())
    fireEvent.click(screen.getByRole('button', { name: 'B' }))
    await screen.findByRole('dialog', { name: 'Menu B' })
  })

  it.each([0, 16, 50, 100])(
    'resolves rapid switches at %ims intervals without stacking or locking',
    async (interval) => {
      setup()
      fireEvent.click(screen.getByRole('button', { name: 'A' }))
      await act(() => new Promise((resolve) => setTimeout(resolve, interval)))
      fireEvent.click(screen.getByRole('button', { name: 'B' }))
      await act(() => new Promise((resolve) => setTimeout(resolve, interval)))
      fireEvent.click(screen.getByRole('button', { name: 'C' }))
      await screen.findByRole('dialog', { name: 'Menu C' })
      expect(document.querySelectorAll('[data-pill-menu-phase]')).toHaveLength(1)
      fireEvent.keyDown(screen.getByRole('textbox', { name: 'Search C' }), { key: 'Escape' })
      await waitFor(() => expect(document.querySelector('[data-pill-menu-phase]')).toBeNull())
      fireEvent.click(screen.getByRole('button', { name: 'A' }))
      expect(screen.getByRole('dialog', { name: 'Menu A' })).toBeInTheDocument()
    }
  )

  it('keeps the parent open when a nested currency-style popover closes', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    fireEvent.click(screen.getByRole('button', { name: 'Nested A' }))
    expect(screen.getByRole('dialog', { name: 'Nested menu A' })).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('textbox', { name: 'Nested search' }), { key: 'Escape' })
    await waitFor(() => expect(screen.queryByRole('dialog', { name: 'Nested menu A' })).toBeNull())
    expect(screen.getByRole('dialog', { name: 'Menu A' })).toBeInTheDocument()
  })

  it('dismisses the editor when its day collapses', async () => {
    setup()
    fireEvent.click(screen.getByRole('button', { name: 'A' }))
    fireEvent.click(screen.getByRole('button', { name: 'Collapse day' }))
    await waitFor(() => expect(document.querySelector('[data-pill-menu-phase]')).toBeNull())
  })
})
