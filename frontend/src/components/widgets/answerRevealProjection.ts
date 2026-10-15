/** Reuse completed blocks without changing the existing clipper's boundary rules.
 * Zero-budget results are retained: empty evidence/structural nodes are observable.
 * One projection belongs to one immutable document + evidence revision.
 */
export function createRevealProjection<T>(
  blocks: readonly T[],
  clip: (block: T, budget: { remaining: number }) => T | null
): (visibleChars: number) => T[] {
  let zeroEntries: { index: number; block: T }[] | undefined
  const completed = new Map<number, { consumed: number; block: T | null }>()
  return (visibleChars) => {
    const budget = { remaining: visibleChars }
    const result: T[] = []
    let index = 0
    for (; index < blocks.length && budget.remaining > 0; index += 1) {
      const cached = completed.get(index)
      const before = budget.remaining
      let block: T | null
      // Strict > preserves trailing zero-width nodes at the exact boundary.
      if (cached && before > cached.consumed) {
        budget.remaining -= cached.consumed
        block = cached.block
      } else {
        block = clip(blocks[index], budget)
        if (budget.remaining > 0) {
          completed.set(index, { consumed: before - budget.remaining, block })
        }
      }
      if (block !== null) result.push(block)
    }
    if (index < blocks.length) {
      zeroEntries ??= blocks.flatMap((block, index) => {
        const clipped = clip(block, { remaining: 0 })
        return clipped === null ? [] : [{ index, block: clipped }]
      })
      let low = 0
      let high = zeroEntries.length
      while (low < high) {
        const middle = (low + high) >>> 1
        if (zeroEntries[middle].index < index) low = middle + 1
        else high = middle
      }
      for (; low < zeroEntries.length; low += 1) result.push(zeroEntries[low].block)
    }
    return result
  }
}
