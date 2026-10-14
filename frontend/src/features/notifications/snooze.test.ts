import { describe, expect, it } from 'vitest'
import { customSnoozeDate, parseSnooze, snoozePresets } from './snooze'

describe('snooze dates', () => {
  it('uses the account timezone across midnight and month boundaries', () => {
    const presets = snoozePresets('Asia/Hong_Kong', new Date('2026-01-31T15:00:00Z'))
    expect(presets[2].at.toISOString()).toBe('2026-02-01T09:00:00.000+08:00')
    expect(presets[4].at.getMonth()).toBe(1)
    expect(presets[4].at.getDate()).toBe(28)
  })
  it('rejects nonexistent daylight saving times', () => {
    expect(customSnoozeDate('2026-03-08', '02:30', 'America/New_York')).toBeNull()
  })
  it('parses natural language using Chrono and preserves the account zone', async () => {
    const date = await parseSnooze(
      'tomorrow at 9am',
      'Asia/Hong_Kong',
      new Date('2026-10-14T13:00:00Z')
    )
    expect(date?.getTime()).toBe(new Date('2026-10-15T01:00:00Z').getTime())
    expect(await parseSnooze('not a date', 'Asia/Hong_Kong')).toBeNull()
  })
})
