import { afterEach, describe, expect, it, vi } from 'vitest'

import { copyTextToClipboard } from '../clipboard'

describe('copyTextToClipboard', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    document.body.innerHTML = ''
  })

  it('falls back to a temporary textarea when Clipboard API permission is blocked', async () => {
    const writeText = vi.fn().mockRejectedValue(new DOMException('Denied', 'NotAllowedError'))
    const execCommand = vi.fn().mockReturnValue(true)
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: execCommand,
    })
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText },
    })

    await expect(copyTextToClipboard('hello from chat')).resolves.toBeUndefined()

    expect(writeText).toHaveBeenCalledWith('hello from chat')
    expect(execCommand).toHaveBeenCalledWith('copy')
    expect(document.querySelector('textarea')).toBeNull()
  })
  it('restores the focused draft and its selection even if fallback copying fails', async () => {
    Object.defineProperty(navigator, 'clipboard', {
      configurable: true,
      value: { writeText: vi.fn().mockRejectedValue(new Error('denied')) },
    })
    Object.defineProperty(document, 'execCommand', {
      configurable: true,
      value: vi.fn().mockReturnValue(false),
    })
    const input = document.createElement('textarea')
    input.value = 'keep this draft'
    document.body.append(input)
    input.focus()
    input.setSelectionRange(2, 6)
    await expect(copyTextToClipboard('other text')).rejects.toThrow('Legacy clipboard copy failed')
    expect(input).toHaveFocus()
    expect(input.selectionStart).toBe(2)
    expect(input.selectionEnd).toBe(6)
    expect(input.value).toBe('keep this draft')
    expect(document.querySelectorAll('textarea')).toHaveLength(1)
  })
})
