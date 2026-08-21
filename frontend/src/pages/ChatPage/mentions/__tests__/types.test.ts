import { VESTRY_PLUGINS } from '@/pages/PluginsPage/catalog'
import { describe, expect, it } from 'vitest'

import {
  chatMentionFromPath,
  chatMentionPath,
  chatMentionsEqual,
  mentionFromPlugin,
} from '../types'

describe('chat mention identity', () => {
  it('round-trips a plugin through the canonical wire path', () => {
    const budget = VESTRY_PLUGINS.find((plugin) => plugin.id === 'budget')
    expect(budget).toBeDefined()
    const mention = mentionFromPlugin(budget!)

    expect(chatMentionPath(mention)).toBe('plugin://budget')
    expect(chatMentionFromPath('Budget', 'plugin://budget')).toEqual(mention)
  })

  it('keeps plugin identity distinct from an account with the same id and label', () => {
    const plugin = chatMentionFromPath('Budget', 'plugin://budget')
    const account = chatMentionFromPath('Budget', 'account://budget')
    expect(plugin).not.toBeNull()
    expect(account).not.toBeNull()

    expect(chatMentionsEqual([plugin!], [account!])).toBe(false)
  })

  it('rejects unknown wire path schemes during transcript hydration', () => {
    expect(chatMentionFromPath('Budget', 'skill://budget')).toBeNull()
  })
})
