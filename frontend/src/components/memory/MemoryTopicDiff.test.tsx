import { getSingularPatch, disposeHighlighter } from '@pierre/diffs'
import { render, waitFor, cleanup } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it } from 'vitest'
import { MemoryTopicDiff } from './MemoryTopicDiff'

const patch = [
  'diff --git a/knowledge/test.md b/knowledge/test.md',
  '--- a/knowledge/test.md',
  '+++ b/knowledge/test.md',
  '@@ -1,3 +1,3 @@',
  ' ---',
  '-old wording',
  '+new wording',
  ' ---',
  '',
].join('\n')
afterEach(async () => {
  cleanup()
  await disposeHighlighter()
})

it('renders the actual diff body on a cold highlighter and after reopening', async () => {
  const change = { id: 'test/topic', title: 'Test topic', kind: 'updated' as const, diff: patch }
  const diff = getSingularPatch(patch)
  const view = (open: boolean) => (
    <MemoryRouter>{open ? <MemoryTopicDiff change={change} fileDiff={diff} /> : null}</MemoryRouter>
  )
  const { container, rerender } = render(view(true))
  const expectBody = () =>
    expect(
      container.querySelector('diffs-container')?.shadowRoot?.querySelector('pre')?.textContent
    ).toContain('new wording')
  await waitFor(expectBody)
  rerender(view(false))
  rerender(view(true))
  await waitFor(expectBody)
})
