import { getSingularPatch, disposeHighlighter } from '@pierre/diffs'
import { render, waitFor, cleanup, fireEvent, screen } from '@testing-library/react'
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

it('toggles the real diff renderer between scrolling and wrapping without changing its content', async () => {
  const change = { id: 'test/topic', title: 'Test topic', kind: 'updated' as const, diff: patch }
  const { container } = render(
    <MemoryRouter><MemoryTopicDiff change={change} fileDiff={getSingularPatch(patch)} /></MemoryRouter>
  )
  const body = () => container.querySelector('diffs-container')?.shadowRoot?.querySelector('pre')
  await waitFor(() => expect(body()).toHaveAttribute('data-overflow', 'scroll'))
  const original = body()?.textContent
  const toggle = screen.getByRole('button', { name: 'Word wrap' })
  expect(toggle).toHaveAttribute('aria-pressed', 'false')
  fireEvent.click(toggle)
  await waitFor(() => expect(body()).toHaveAttribute('data-overflow', 'wrap'))
  expect(toggle).toHaveAttribute('aria-pressed', 'true')
  expect(body()?.textContent).toBe(original)
  fireEvent.click(toggle)
  await waitFor(() => expect(body()).toHaveAttribute('data-overflow', 'scroll'))
  expect(toggle).toHaveAttribute('aria-pressed', 'false')
  expect(body()?.textContent).toBe(original)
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
