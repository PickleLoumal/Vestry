import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { PinnedSessionSorting, SortablePinnedSession } from '../PinnedSessionSorting'

function setup() {
  const ids = ['A', 'B', 'C']
  const move = vi.fn()
  const finish = vi.fn()
  render(
    <PinnedSessionSorting ids={ids} onMove={move} onStart={vi.fn()} onFinish={finish}>
      {ids.map((id) => (
        <SortablePinnedSession key={id} id={id} label={id} disabled={false}>
          <button type="button">{id}</button>
        </SortablePinnedSession>
      ))}
    </PinnedSessionSorting>
  )
  const dataTransfer = {
    setData: vi.fn(),
    effectAllowed: 'none',
    dropEffect: 'none',
  }
  return { move, finish, dataTransfer }
}

describe('pinned session native sorting', () => {
  it.each([
    [61, 'before'],
    [89, 'after'],
  ])('uses the pointer half of the target row at y=%s', (clientY, position) => {
    const { move, dataTransfer } = setup()
    const source = screen.getByRole('group', { name: 'Reorder A' })
    const target = screen.getByRole('group', { name: 'Reorder C' })
    vi.spyOn(target, 'getBoundingClientRect').mockReturnValue(new DOMRect(0, 60, 240, 30))
    fireEvent.dragStart(source, { dataTransfer })
    expect(dataTransfer.setData).toHaveBeenCalledWith('text/plain', 'A')
    expect(source).toHaveStyle({ opacity: '0.4', transform: 'scale(0.98)' })
    const over = new Event('dragover', { bubbles: true, cancelable: true })
    Object.defineProperties(over, {
      clientY: { value: clientY },
      dataTransfer: { value: dataTransfer },
    })
    fireEvent(target, over)
    expect(target.parentElement?.querySelector('[data-pinned-drop-position]')).toHaveAttribute(
      'data-pinned-drop-position',
      position
    )
    fireEvent.drop(target, { dataTransfer })
    fireEvent.dragEnd(source, { dataTransfer })
    expect(move).toHaveBeenCalledExactlyOnceWith('A', 'C', position)
    expect(source).toHaveStyle({ opacity: '1' })
  })
  it('ends a cancelled drag without saving a new order', () => {
    const { move, dataTransfer } = setup()
    const source = screen.getByRole('group', { name: 'Reorder A' })
    fireEvent.dragStart(source, { dataTransfer })
    fireEvent.dragEnd(source, { dataTransfer })
    expect(move).not.toHaveBeenCalled()
    expect(source).toHaveStyle({ opacity: '1' })
  })
  it('uses upstream Alt + arrow keyboard reordering', () => {
    const { move } = setup()
    const row = screen.getByRole('group', { name: 'Reorder B' })
    fireEvent.keyDown(row, { key: 'ArrowDown', altKey: true })
    expect(move).toHaveBeenLastCalledWith('B', 'C')
    fireEvent.keyDown(row, { key: 'ArrowUp', altKey: true })
    expect(move).toHaveBeenLastCalledWith('B', 'A')
  })
})
