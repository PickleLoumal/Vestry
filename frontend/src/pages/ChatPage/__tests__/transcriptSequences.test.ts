import { describe, expect, it } from 'vitest'
import { TranscriptSequences } from '../transcriptSequences'

describe('exact transcript sequence ranges', () => {
  it('compacts a long contiguous stream without losing channel identity or gaps', () => {
    const sequences = new TranscriptSequences()
    for (let seq = 1; seq <= 100_000; seq++) sequences.add(`canonical:${seq}`)
    expect(sequences.ranges).toEqual({ canonical: [[1, 100_000]] })
    expect(sequences.has('canonical:50000')).toBe(true)
    expect(sequences.has('sidecar:50000')).toBe(false)
    sequences.add('sidecar:3')
    sequences.add('sidecar:1')
    expect(sequences.has('sidecar:2')).toBe(false)
    sequences.add('sidecar:2')
    sequences.add('sidecar:2')
    expect(sequences.ranges.sidecar).toEqual([[1, 3]])
    expect(sequences.has('canonical:100001')).toBe(false)
  })

  it('matches a Set for shuffled duplicates and survives checkpoint cloning', () => {
    const sequences = new TranscriptSequences()
    const reference = new Set<string>()
    for (let index = 0; index < 2000; index++) {
      const key = `${index % 3 === 0 ? 'sidecar' : 'canonical'}:${(index * 37) % 701}`
      expect(sequences.has(key)).toBe(reference.has(key))
      sequences.add(key)
      reference.add(key)
    }
    const restored = new TranscriptSequences(structuredClone(sequences.ranges))
    for (const kind of ['sidecar', 'canonical', 'protocol-failure']) {
      for (let seq = 0; seq < 702; seq++) {
        expect(restored.has(`${kind}:${seq}`)).toBe(reference.has(`${kind}:${seq}`))
      }
    }
    expect(restored.includes(sequences.ranges)).toBe(true)
    expect(restored.includes({ canonical: [[0, 1000]] })).toBe(false)
    restored.clear()
    expect(sequences.has([...reference][0])).toBe(true)
  })
})
