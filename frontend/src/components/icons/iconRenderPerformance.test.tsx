import { Profiler } from 'react'
import { render } from '@testing-library/react'
import { expect, it, vi } from 'vitest'
import { VestryIcon } from './VestryIcon'
import { VESTRY_ICON_CATALOG } from './vestryIconCatalog'
import { ICON_STYLE_STORAGE_KEY } from './iconStylePreference'
import { ICON_APPEARANCE_STORAGE_KEY } from './iconAppearance'

it('keeps preference IO bounded on mount and skips unchanged icon renders', () => {
  const get = vi.spyOn(Storage.prototype, 'getItem')
  const durations: number[] = []
  const gallery = () => <Profiler id="icons" onRender={(_id, _phase, duration) => durations.push(duration)}>{VESTRY_ICON_CATALOG.map(icon => <VestryIcon key={icon.id} name={icon.id} />)}</Profiler>
  const { rerender } = render(gallery())
  const reads = () => get.mock.calls.filter(([key]) => [ICON_STYLE_STORAGE_KEY, ICON_APPEARANCE_STORAGE_KEY].includes(key)).length
  const mountReads = reads()
  const before = document.body.innerHTML
  get.mockClear()
  rerender(gallery())
  expect(mountReads).toBeLessThanOrEqual(4)
  expect(reads()).toBe(0)
  expect(document.body.innerHTML).toBe(before)
  get.mockRestore()
})
