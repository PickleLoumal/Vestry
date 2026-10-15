import { describe, expect, it } from 'vitest'
import { sourceFaviconUrl } from './SourceFavicon'

describe('source favicon identity', () => {
  it('preserves the actual host instead of replacing it with a display domain', () => {
    expect(sourceFaviconUrl('https://www.example.com/news')).toContain('domain=www.example.com&')
    expect(sourceFaviconUrl('https://news.example.com/article')).toContain('domain=news.example.com&')
  })
  it('shares the browser cache key across pages without sending paths or queries', () => {
    expect(sourceFaviconUrl('https://example.com/a?private=value')).toBe(sourceFaviconUrl('example.com'))
  })
  it.each(['javascript:alert(1)', 'file:///tmp/icon', 'https://user:pass@example.com', ''])('does not request an icon for %s', (source) => {
    expect(sourceFaviconUrl(source)).toBeUndefined()
  })
})
