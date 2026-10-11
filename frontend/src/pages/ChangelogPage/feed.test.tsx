import { act, render } from '@testing-library/react'
import type { Plugin, UserConfig } from 'vite'
import { afterEach, describe, expect, it, vi } from 'vitest'
import changelogConfig from '../../../vite.changelog.config'
import { changelogFeedSchema } from '../../lib/changelogFeed'
import { ChangelogPage } from './index'

// Exercise our publication hook without loading esbuild into jsdom.
vi.mock('vite', () => ({ defineConfig: (config: unknown) => config }))
vi.mock('@vitejs/plugin-react', () => ({ default: () => ({ name: 'react' }) }))

vi.mock('./data', () => ({
  CHANGELOG_DATA: [
    {
      version: '0.3.0',
      date: 'October 10, 2026',
      tags: [],
      title: 'Published release',
      description: 'Release contents',
      groups: [],
    },
  ],
}))

afterEach(() => {
  window.history.replaceState(null, '', '/')
})

describe('published changelog', () => {
  it('emits a standard feed at the route the desktop fetches', async () => {
    const config = changelogConfig as UserConfig
    const plugins = await Promise.all(config.plugins ?? [])
    const plugin = plugins
      .flat()
      .find(
        (candidate) => candidate && 'name' in candidate && candidate.name === 'changelog-feed'
      ) as Plugin
    const emitFile = vi.fn()
    expect(typeof plugin.generateBundle).toBe('function')
    await Reflect.apply(plugin.generateBundle as (...args: unknown[]) => unknown, { emitFile }, [
      {},
      {},
      false,
    ])
    const asset = emitFile.mock.calls[0][0]
    expect(asset.fileName).toBe('feed.json')
    const feed = changelogFeedSchema.parse(JSON.parse(asset.source))
    expect(feed.items[0].content_text).toBe('Release contents')
    expect(feed.items[0].url).toBe('https://vestry-changelog.vercel.app/changelog#release-0.3.0')
  })

  it('scrolls to a linked release after client rendering and on hash navigation', () => {
    const scroll = vi.fn()
    Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', {
      configurable: true,
      value: scroll,
    })
    window.history.replaceState(null, '', '/changelog#release-0.3.0')
    render(<ChangelogPage />)
    expect(scroll).toHaveBeenCalledWith({ block: 'start' })
    expect(scroll.mock.contexts[0]).toBe(document.getElementById('release-0.3.0'))
    act(() => window.dispatchEvent(new HashChangeEvent('hashchange')))
    expect(scroll).toHaveBeenCalledTimes(2)
  })
})
