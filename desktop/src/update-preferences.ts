import * as fs from 'node:fs'
import * as path from 'node:path'
import type { DesktopUpdateChannel, DesktopUpdatePreferences } from '../../packages/runtime-contracts/src/desktop-updates'

export function normalizeUpdatePreferences(value: unknown, defaultChannel: DesktopUpdateChannel): DesktopUpdatePreferences {
  const record = value && typeof value === 'object' ? value as Record<string, unknown> : {}
  return {
    autoCheck: typeof record.autoCheck === 'boolean' ? record.autoCheck : true,
    autoDownload: typeof record.autoDownload === 'boolean' ? record.autoDownload : true,
    channel: record.channel === 'stable' || record.channel === 'beta' ? record.channel : defaultChannel,
  }
}

export function parseUpdatePreferences(value: unknown): DesktopUpdatePreferences {
  if (!value || typeof value !== 'object' || Array.isArray(value) ||
      !('autoCheck' in value) || typeof value.autoCheck !== 'boolean' ||
      !('autoDownload' in value) || typeof value.autoDownload !== 'boolean' ||
      !('channel' in value) || (value.channel !== 'stable' && value.channel !== 'beta')) {
    throw new Error('Invalid update preferences')
  }
  return { autoCheck: value.autoCheck, autoDownload: value.autoDownload, channel: value.channel }
}

export function readUpdatePreferences(file: string, defaultChannel: DesktopUpdateChannel): DesktopUpdatePreferences {
  try { return normalizeUpdatePreferences(JSON.parse(fs.readFileSync(file, 'utf8')), defaultChannel) }
  catch { return normalizeUpdatePreferences(null, defaultChannel) }
}

export function writeUpdatePreferences(file: string, preferences: DesktopUpdatePreferences): void {
  writeUpdateJson(file, preferences)
}

export type SkippedUpdateVersions = Partial<Record<DesktopUpdateChannel, string>>

export function readSkippedUpdateVersions(file: string): SkippedUpdateVersions {
  try {
    const value = JSON.parse(fs.readFileSync(file, 'utf8'))
    return Object.fromEntries(['stable', 'beta'].filter(channel => typeof value?.[channel] === 'string')
      .map(channel => [channel, value[channel]]))
  } catch { return {} }
}

export function writeSkippedUpdateVersions(file: string, versions: SkippedUpdateVersions): void {
  writeUpdateJson(file, versions)
}

function writeUpdateJson(file: string, value: unknown): void {
  fs.mkdirSync(path.dirname(file), { recursive: true })
  const temporary = `${file}.tmp`
  fs.writeFileSync(temporary, JSON.stringify(value, null, 2), { mode: 0o600 })
  fs.renameSync(temporary, file)
}
