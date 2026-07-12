import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { ChatTranscriptViewMenu } from '../ChatTranscriptViewMenu'

describe('ChatTranscriptViewMenu', () => {
  it('moves answer, facts, and sources into the icon menu', async () => {
    const onChange = vi.fn()
    render(<ChatTranscriptViewMenu value="answer" onChange={onChange} />)

    fireEvent.pointerDown(screen.getByRole('button', { name: 'Chat view menu' }), {
      button: 0,
      ctrlKey: false,
    })

    expect(await screen.findByRole('menuitem', { name: 'Answer' })).toBeInTheDocument()
    expect(screen.getByRole('menuitem', { name: 'Facts' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('menuitem', { name: 'Sources' }))

    expect(onChange).toHaveBeenCalledWith('sources')
  })
})
