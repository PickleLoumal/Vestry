import type { EvidenceItem } from '@vestry/runtime-contracts'

/** Reuse located mail content; never treat a delivery header as the email body. */
export function gmailCitationPreview(items: readonly EvidenceItem[]): string | null {
  const mail = items.filter((item) => item.metadata?.plugin === 'gmail')
  const bodies = mail.filter((item) =>
    /\.body\.\d+\.text$/.test(item.locator) || /\.body\.content$/.test(item.locator) || /\.parts\.\d+\.(?:text|html)$/.test(item.locator)
  )
  const snippets = mail.filter((item) => item.metadata?.snippet_only === true || /\.snippet$/.test(item.locator))
  for (const item of [...bodies, ...snippets]) {
    const value = item.display_value.trim()
    if (!value) continue
    if (item.metadata?.format === 'readable') return value
    if (/<(?:!doctype|html|head|body|div|p|table|br|span|a)(?:\s|>)/i.test(value)) {
      const document = new DOMParser().parseFromString(value, 'text/html')
      document.querySelectorAll('style, script, head').forEach((node) => node.remove())
      document.querySelectorAll('br, p, div, tr, li').forEach((node) => node.append(' '))
      const text = document.body.textContent?.replace(/\s+/g, ' ').trim()
      if (text) return text
    } else {
      return value
    }
  }
  return null
}
