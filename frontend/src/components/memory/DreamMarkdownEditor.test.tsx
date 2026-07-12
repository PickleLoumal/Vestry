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

    expect(await screen.findByRole('heading', { name: 'Cashflow Profile' })).toBeInTheDocument()
    expect(screen.getByText('stable')).toHaveClass('font-semibold')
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
