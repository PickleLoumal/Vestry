/** Exact durable-sequence deduplication without retaining one string per token. */
export type TranscriptSequenceRanges = Record<string, [number, number][]>

export class TranscriptSequences {
  readonly ranges: TranscriptSequenceRanges

  constructor(ranges: TranscriptSequenceRanges = {}) {
    this.ranges = ranges
  }

  private locate(key: string): {
    kind: string
    seq: number
    ranges: [number, number][]
    index: number
  } {
    const separator = key.lastIndexOf(':')
    const kind = key.slice(0, separator)
    const seq = Number(key.slice(separator + 1))
    const ranges = this.ranges[kind] ?? []
    let low = 0
    let high = ranges.length
    while (low < high) {
      const middle = (low + high) >>> 1
      if (ranges[middle][1] < seq) low = middle + 1
      else high = middle
    }
    return { kind, seq, ranges, index: low }
  }

  has(key: string): boolean {
    const { seq, ranges, index } = this.locate(key)
    return index < ranges.length && ranges[index][0] <= seq
  }

  add(key: string): void {
    const { kind, seq, ranges, index } = this.locate(key)
    if (index < ranges.length && ranges[index][0] <= seq) return
    const previous = ranges[index - 1]
    const next = ranges[index]
    if (previous && previous[1] + 1 === seq) {
      previous[1] = seq
      if (next && next[0] === seq + 1) {
        previous[1] = next[1]
        ranges.splice(index, 1)
      }
    } else if (next && next[0] === seq + 1) {
      next[0] = seq
    } else {
      ranges.splice(index, 0, [seq, seq])
    }
    this.ranges[kind] = ranges
  }

  includes(other: TranscriptSequenceRanges): boolean {
    return Object.entries(other).every(([kind, intervals]) =>
      intervals.every(([start, end]) => {
        const { ranges, index } = this.locate(`${kind}:${start}`)
        return index < ranges.length && ranges[index][0] <= start && ranges[index][1] >= end
      })
    )
  }

  clear(): void {
    for (const kind of Object.keys(this.ranges)) delete this.ranges[kind]
  }
}
