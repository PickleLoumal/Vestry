import { describe, expect, it } from 'vitest'
import { moveVisiblePinned, orderPinnedIds } from '../pinnedSessionOrder'
describe('pinned chat ordering', () => {
  it('deduplicates saved IDs and appends newly pinned chats in stable order', () => {
    expect(orderPinnedIds(['A', 'B', 'C'], ['C', 'deleted', 'C', 'A'])).toEqual(['C', 'A', 'B'])
  })
  it('moves upward and downward to the indicated slot without moving filtered-out chats', () => {
    expect(moveVisiblePinned(['A', 'hidden', 'B', 'C'], ['A', 'B', 'C'], 'A', 'C')).toEqual([
      'B',
      'hidden',
      'C',
      'A',
    ])
    expect(moveVisiblePinned(['A', 'hidden', 'B', 'C'], ['A', 'B', 'C'], 'C', 'A')).toEqual([
      'C',
      'hidden',
      'A',
      'B',
    ])
    expect(moveVisiblePinned(['A', 'B'], ['A'], 'A', 'B')).toEqual(['A', 'B'])
  })
  it('inserts before or after the hovered row in either direction and preserves hidden slots', () => {
    const ids = ['A', 'hidden', 'B', 'C']
    const visible = ['A', 'B', 'C']
    expect(moveVisiblePinned(ids, visible, 'A', 'C', 'before')).toEqual(['B', 'hidden', 'A', 'C'])
    expect(moveVisiblePinned(ids, visible, 'A', 'C', 'after')).toEqual(['B', 'hidden', 'C', 'A'])
    expect(moveVisiblePinned(ids, visible, 'C', 'A', 'before')).toEqual(['C', 'hidden', 'A', 'B'])
    expect(moveVisiblePinned(ids, visible, 'C', 'A', 'after')).toEqual(['A', 'hidden', 'C', 'B'])
  })
})
