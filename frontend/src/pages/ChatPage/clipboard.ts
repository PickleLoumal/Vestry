export async function copyTextToClipboard(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    return
  } catch {
    fallbackCopyText(text)
  }
}

function fallbackCopyText(text: string): void {
  const active = document.activeElement instanceof HTMLElement ? document.activeElement : null
  const selection =
    active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement
      ? {
          start: active.selectionStart,
          end: active.selectionEnd,
          direction: active.selectionDirection,
        }
      : null
  const textarea = document.createElement('textarea')
  textarea.value = text
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.top = '0'
  textarea.style.left = '-9999px'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.focus()
  textarea.select()

  try {
    const copied = document.execCommand('copy')
    if (!copied) {
      throw new Error('Legacy clipboard copy failed')
    }
  } finally {
    textarea.remove()
    active?.focus({ preventScroll: true })
    if (
      selection?.start != null &&
      selection.end != null &&
      (active instanceof HTMLInputElement || active instanceof HTMLTextAreaElement)
    ) {
      active.setSelectionRange(selection.start, selection.end, selection.direction ?? undefined)
    }
  }
}
