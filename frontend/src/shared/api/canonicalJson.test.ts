import { createHash } from 'node:crypto'
import { describe, expect, it } from 'vitest'
import vectors from '../../../../tests/golden/canonical_json_vectors.json'

import { canonicalJsonBytes, canonicalJsonString } from '@vestry/runtime-contracts'

describe('canonical JSON', () => {
  for (const vector of vectors) {
    it(`matches the shared ${vector.name} vector`, () => {
      expect(canonicalJsonString(vector.value)).toBe(vector.canonical)
      expect(createHash('sha256').update(canonicalJsonBytes(vector.value)).digest('hex')).toBe(
        vector.sha256
      )
    })
  }

  it('rejects lone UTF-16 surrogates', () => {
    expect(() => canonicalJsonString('\ud800')).toThrow('Unicode scalar values')
  })
})
