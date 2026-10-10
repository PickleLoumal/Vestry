import * as fs from 'node:fs'
import * as path from 'node:path'
import { createHash } from 'node:crypto'
import { gunzipSync } from 'node:zlib'
import { setTimeout as retryDelay } from 'node:timers/promises'
import { Updater } from 'tuf-js'
import policy from '../config/business-update-policy.json'
import { isTransientUpdateError } from './update-network'

export interface BusinessUpdateConfig {
  enabled: boolean
  repositoryUrl: string
  checkIntervalSeconds?: number
}
export interface BusinessContract {
  format: number
  appVersion: string
  baseSha: string
  frozenFingerprint: string
}
export interface BusinessPackage extends BusinessContract {
  sourceSha: string
  files: Record<string, string>
}
interface Selection { active: string | null; previous: string | null; trial: string | null; rejected: string[] }
export interface BusinessRuntime {
  prepare: () => Promise<boolean>
  restart: (backendRoot: string, sourceSha: string | null, bundleId: string | null) => Promise<void>
  isStopping: () => boolean
  complete: () => void
  onEvent: (event: string, fields: Record<string, unknown>) => void
}
const digestOf = (data: Buffer) => createHash('sha256').update(data).digest('hex')
const DIGEST = /^[a-f0-9]{64}$/
const SHA = /^[a-f0-9]{40}$/

export function isBusinessPath(name: string): boolean {
  return name.startsWith('vestry/') && !name.split('/').some(p => !p || p === '.' || p === '..') &&
    !name.includes('\\') && !name.includes('\0') && !name.includes('__pycache__') &&
    policy.extensions.includes(path.posix.extname(name)) &&
    !policy.frozenFiles.includes(name) && !policy.frozenPrefixes.some(p => name.startsWith(p))
}
export function decodeBusinessPackage(bytes: Buffer, contract: BusinessContract): BusinessPackage {
  if (bytes.length > policy.maxCompressedBytes) throw new Error('Business download exceeds size limit')
  const pkg = JSON.parse(gunzipSync(bytes, { maxOutputLength: policy.maxExpandedBytes }).toString('utf8')) as BusinessPackage
  if (pkg.format !== policy.format || pkg.appVersion !== contract.appVersion ||
      pkg.baseSha !== contract.baseSha || pkg.frozenFingerprint !== contract.frozenFingerprint ||
      typeof pkg.sourceSha !== 'string' || !SHA.test(pkg.sourceSha)) {
    throw new Error('Business package is incompatible with this installed runtime')
  }
  if (!pkg.files || Array.isArray(pkg.files) || typeof pkg.files !== 'object' ||
      !Object.hasOwn(pkg.files, 'vestry/__init__.py') || !Object.hasOwn(pkg.files, 'vestry/presentation/app.py')) {
    throw new Error('Business package is not a complete source snapshot')
  }
  for (const [name, content] of Object.entries(pkg.files)) {
    if (!isBusinessPath(name) || typeof content !== 'string') throw new Error(`Invalid business file: ${name}`)
  }
  return pkg
}

/** One owner for verified downloads and crash-safe source selection. Never touches data or migrations. */
export class BusinessUpdates {
  private readonly contract: BusinessContract
  private selection: Selection
  private checking: Promise<void> | null = null
  private timer: NodeJS.Timeout | null = null
  private readonly metadataDir: string
  private readonly stateFile: string

  constructor(private readonly baseline: string, private readonly home: string,
    private readonly config: BusinessUpdateConfig, private readonly runtime: BusinessRuntime) {
    const url = new URL(config.repositoryUrl)
    if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw new Error('Business repository must be an HTTPS URL')
    this.contract = JSON.parse(fs.readFileSync(path.join(baseline, 'business-update-contract.json'), 'utf8'))
    this.metadataDir = path.join(home, 'metadata')
    this.stateFile = path.join(home, 'selection.json')
    fs.mkdirSync(this.metadataDir, { recursive: true, mode: 0o700 })
    fs.mkdirSync(path.join(home, 'downloads'), { recursive: true, mode: 0o700 })
    const rootCache = path.join(this.metadataDir, 'root.json')
    if (!fs.existsSync(rootCache)) fs.copyFileSync(path.join(baseline, 'business-update-root.json'), rootCache)
    try { this.selection = this.readSelection() }
    catch (error) {
      this.selection = { active: null, previous: null, trial: null, rejected: [] }
      this.runtime.onEvent('selection_rejected', { error: String(error) })
      this.save()
    }
  }

  private readSelection(): Selection {
    if (!fs.existsSync(this.stateFile)) return { active: null, previous: null, trial: null, rejected: [] }
    const state = JSON.parse(fs.readFileSync(this.stateFile, 'utf8')) as Selection
    if (![state.active, state.previous, state.trial].every(v => v === null || typeof v === 'string' && DIGEST.test(v)) ||
        !Array.isArray(state.rejected) || !state.rejected.every(v => typeof v === 'string' && DIGEST.test(v))) {
      throw new Error('Invalid business selection state')
    }
    return state
  }
  get baselineSourceSha(): string { return this.contract.baseSha }
  private save(): void {
    const temp = `${this.stateFile}.tmp`
    const fd = fs.openSync(temp, 'w', 0o600)
    try { fs.writeFileSync(fd, JSON.stringify(this.selection)); fs.fsyncSync(fd) } finally { fs.closeSync(fd) }
    fs.renameSync(temp, this.stateFile)
  }
  private archive(id: string): string { return path.join(this.home, 'downloads', `${id}.json.gz`) }
  private load(id: string): BusinessPackage {
    const bytes = fs.readFileSync(this.archive(id))
    if (digestOf(bytes) !== id) throw new Error('Cached business package hash mismatch')
    return decodeBusinessPackage(bytes, this.contract)
  }
  private materialize(id: string, pkg: BusinessPackage): string {
    const destination = path.join(this.home, 'packages', id)
    const temp = `${destination}.staging`
    fs.mkdirSync(path.dirname(destination), { recursive: true, mode: 0o700 })
    fs.rmSync(temp, { recursive: true, force: true })
    // Preserve the installed migration files, launcher, native configuration and notices.
    fs.cpSync(this.baseline, temp, { recursive: true, filter: source => !source.split(path.sep).includes('__pycache__') })
    const removeBusiness = (directory: string): void => {
      for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
        const full = path.join(directory, entry.name)
        if (entry.isDirectory()) removeBusiness(full)
        else if (isBusinessPath(path.relative(temp, full).split(path.sep).join('/'))) fs.unlinkSync(full)
      }
    }
    removeBusiness(path.join(temp, 'vestry'))
    for (const [name, content] of Object.entries(pkg.files)) {
      const file = path.join(temp, name)
      fs.mkdirSync(path.dirname(file), { recursive: true })
      fs.writeFileSync(file, content, { mode: 0o600 })
    }
    fs.rmSync(destination, { recursive: true, force: true })
    fs.renameSync(temp, destination)
    return destination
  }

  /** An interrupted trial is rejected before launching any code on the next offline boot. */
  boot(): { backendRoot: string; sourceSha: string | null; bundleId: string | null } {
    if (this.selection.trial) {
      this.selection.rejected.push(this.selection.trial)
      this.selection.active = this.selection.previous
      this.selection.trial = null
      this.save()
      this.runtime.onEvent('interrupted_trial_restored', {})
    }
    const id = this.selection.active
    if (id) {
      try {
        const pkg = this.load(id)
        return { backendRoot: this.materialize(id, pkg), sourceSha: pkg.sourceSha, bundleId: id }
      } catch (error) {
        this.runtime.onEvent('cached_package_rejected', { error: String(error) })
        this.selection.rejected.push(id)
        this.selection.active = null
        this.selection.previous = null
        this.save()
      }
    }
    return { backendRoot: this.baseline, sourceSha: null, bundleId: null }
  }

  rejectActive(): void {
    if (this.selection.active) this.selection.rejected.push(this.selection.active)
    this.selection.active = this.selection.previous
    this.selection.previous = null
    this.selection.trial = null
    this.save()
  }

  start(): void {
    void this.check().catch(error => this.runtime.onEvent('check_failed', { error: String(error) }))
    const seconds = this.config.checkIntervalSeconds ?? 60
    this.timer = setInterval(() => {
      void this.check().catch(error => this.runtime.onEvent('check_failed', { error: String(error) }))
    }, Math.min(300, Math.max(30, seconds)) * 1000)
    this.timer.unref()
  }
  stop(): void { if (this.timer) clearInterval(this.timer); this.timer = null }
  check(): Promise<void> {
    if (this.checking) return this.checking
    this.checking = this.checkOnce().finally(() => { this.checking = null })
    return this.checking
  }
  private async downloadPackage(): Promise<{ id: string; pkg: BusinessPackage } | null> {
    for (let attempt = 1; ; attempt++) {
      if (this.runtime.isStopping()) return null
      const updater = new Updater({ metadataDir: this.metadataDir, metadataBaseUrl: this.config.repositoryUrl,
        targetDir: path.join(this.home, 'downloads'), targetBaseUrl: this.config.repositoryUrl,
        config: { fetchTimeout: 30_000, fetchRetry: 0, maxRootRotations: 32 } })
      try {
        await updater.refresh()
        const target = await updater.getTargetInfo('business.json.gz')
        if (!target) return null
        const id = target.hashes.sha256
        if (!DIGEST.test(id) || target.length > policy.maxCompressedBytes) throw new Error('Invalid business target')
        if (id === this.selection.active || this.selection.rejected.includes(id)) return null
        const archive = this.archive(id)
        if (!await updater.findCachedTarget(target, archive)) await updater.downloadTarget(target, archive)
        return { id, pkg: this.load(id) }
      } catch (error) {
        if (this.runtime.isStopping()) return null
        if (attempt >= 2 || !isTransientUpdateError(error)) throw error
        // tuf-js's fetch retry ends at the headers. Retry the entire verified
        // download so a timeout while consuming the body is covered as well.
        this.runtime.onEvent('download_retry', { attempt: attempt + 1, error: String(error) })
        await retryDelay(1_000)
      }
    }
  }
  private async checkOnce(): Promise<void> {
    const downloaded = await this.downloadPackage()
    if (!downloaded) return
    const { id, pkg } = downloaded
    if (pkg.sourceSha === this.contract.baseSha && !this.selection.active) return
    if (this.runtime.isStopping()) return
    // Finish expensive staging before closing backend admission.
    const backendRoot = this.materialize(id, pkg)
    if (!await this.runtime.prepare()) {
      this.runtime.onEvent('waiting_for_tasks', { sourceSha: pkg.sourceSha })
      return
    }
    try {
      const previous = this.selection.active
      this.selection.previous = previous
      this.selection.trial = id
      this.save()
      try {
        await this.runtime.restart(backendRoot, pkg.sourceSha, id)
        this.selection.active = id
        this.selection.trial = null
        this.save()
        this.runtime.onEvent('activated', { bundleId: id, sourceSha: pkg.sourceSha })
      } catch (error) {
        this.selection.active = previous
        this.selection.trial = null
        this.selection.rejected.push(id)
        this.save()
        const old = previous ? this.load(previous) : null
        await this.runtime.restart(previous ? this.materialize(previous, old!) : this.baseline, old?.sourceSha ?? null, previous)
        this.runtime.onEvent('startup_failed_restored', { rejectedBundle: id, error: String(error) })
      }
    } finally { this.runtime.complete() }
  }
}
