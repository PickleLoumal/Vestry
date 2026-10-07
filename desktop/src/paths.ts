import { app } from 'electron'
import * as fs from 'node:fs'
import * as path from 'node:path'

/**
 * Filesystem layout for the two runtime shapes.
 *
 * Dev (repo checkout):
 *   python      = <repo>/venv/bin/python
 *   backendRoot = <repo>              (vestry/, alembic/, alembic.ini)
 *   staticDir   = <repo>/frontend/dist
 *   pgBinDir    = resolved by pgembed inside the venv (or Resources/pg/bin when packaged)
 *
 * Packaged (.app bundle, everything under process.resourcesPath):
 *   python      = Resources/python/bin/python3
 *   backendRoot = Resources/backend
 *   staticDir   = Resources/frontend
 *   pgBinDir    = Resources/pg/bin
 */
export interface RuntimePaths {
  python: string
  backendRoot: string
  staticDir: string
  pgBinDir: string | null
  appConfigFile: string
}

export function repoRoot(): string {
  // dist/main.js -> desktop/ -> repo root
  return path.resolve(__dirname, '..', '..')
}

export function resolveRuntimePaths(): RuntimePaths {
  if (app.isPackaged) {
    const resources = process.resourcesPath
    return {
      python: path.join(resources, 'python', 'bin', 'python3'),
      backendRoot: path.join(resources, 'backend'),
      staticDir: path.join(resources, 'frontend'),
      pgBinDir: path.join(resources, 'pg', 'bin'),
      appConfigFile: path.join(resources, 'app-config.json'),
    }
  }
  const root = repoRoot()
  return {
    python: process.env.VESTRY_PYTHON || path.join(root, 'venv', 'bin', 'python'),
    backendRoot: root,
    staticDir: path.join(root, 'frontend', 'dist'),
    pgBinDir: process.env.VESTRY_PG_BIN || null,
    appConfigFile: path.join(root, 'desktop', 'config', 'app-config.json'),
  }
}

export interface AppConfig {
  supabaseUrl?: string
  supabaseAnonKey?: string
  supabasePublishableKey?: string
  sentry?: {
    enabled?: boolean
    desktopDsn?: string
    sidecarDsn?: string
    environment?: 'development' | 'beta' | 'production'
  }
  feedback?: {
    enabled?: boolean
    apiUrl?: string
    maxQueuedItems?: number
    queueTtlDays?: number
  }
  privacy?: {
    supabaseRegion?: string
    supabaseRetention?: string
    sentryRetention?: string
    privacyNoticeUrl?: string
    privacyRequestUrl?: string
  }
  license?: { enforce?: boolean; graceDays?: number }
  updates?: {
    enabled?: boolean
    channel?: 'beta' | 'stable'
    checkIntervalHours?: number
    checkIntervalMinutes?: number
  }
  businessUpdates?: {
    enabled: boolean
    repositoryUrl: string
    checkIntervalSeconds?: number
  }
}

export function loadAppConfig(configFile: string): AppConfig {
  try {
    return JSON.parse(fs.readFileSync(configFile, 'utf-8')) as AppConfig
  } catch {
    return {}
  }
}
