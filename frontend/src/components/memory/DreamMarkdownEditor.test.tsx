import { act, render, screen, waitFor } from '@testing-library/react'
import { $getRoot, $isTextNode, type LexicalEditor } from 'lexical'
import { createRef } from 'react'
import { describe, expect, it, vi } from 'vitest'

import { DreamMarkdownEditor } from './DreamMarkdownEditor'

describe('DreamMarkdownEditor', () => {
  it('keeps rendered Markdown directly editable and serializes node edits back to Markdown', async () => {
    const editorRef = createRef<LexicalEditor>()
    const onMarkdownChange = vi.fn()

    render(
      <DreamMarkdownEditor
        markdown={'## Cashflow Profile\n\nThe buffer is **stable**.'}
        onMarkdownChange={onMarkdownChange}
        editorRef={editorRef}
      />
    )

    const heading = await screen.findByRole('heading', { name: 'Cashflow Profile' })
    expect(heading).toHaveClass('vestry-type-title')
    expect(screen.getByText('The buffer is', { exact: false }).closest('p')).toHaveClass(
      'vestry-type-normal'
    )
    expect(screen.getByText('stable')).toHaveClass('font-semibold')
    expect(screen.getByTestId('dream-profile-body')).toHaveClass('vestry-type-normal')
    expect(screen.getByTestId('dream-profile-body')).toHaveAttribute('contenteditable', 'true')

    act(() => {
      editorRef.current?.update(
        () => {
          const headingText = $getRoot().getFirstChild()?.getFirstChild()
          if ($isTextNode(headingText)) headingText.setTextContent('Updated cashflow profile')
        },
        { discrete: true }
      )
    })

    await waitFor(() =>
      expect(onMarkdownChange).toHaveBeenLastCalledWith(
        '## Updated cashflow profile\n\nThe buffer is **stable**.'
      )
    )
  })
})
