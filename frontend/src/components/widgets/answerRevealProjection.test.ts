import { expect, it } from 'vitest'
import { createRevealProjection } from './answerRevealProjection'

it('reuses completed blocks within one answer without changing reveal boundary results', () => {
  type Block = { text: string }
  const first = { text: 'first' }
  const second = { text: 'second' }
  const third = { text: 'third' }
  const visits = new Map<Block, number>()
  const clip = (block: Block, budget: { remaining: number }) => {
    visits.set(block, (visits.get(block) ?? 0) + 1)
    const text = block.text.slice(0, budget.remaining)
    budget.remaining -= text.length
    return text ? { text } : null
  }
  const projection = createRevealProjection([first, second, third], clip)
  projection(1)
  const old = projection(7)[0]
  visits.clear()
  expect(projection(8)[0]).toBe(old)
  expect(visits.get(first)).toBeUndefined()
  const uncached = createRevealProjection([first, second, third], clip)
  for (const cursor of [0, 1, 5, 6, 8, 11, 12, 16, 17, 5, 0])
    expect(projection(cursor)).toEqual(uncached(cursor))
})
