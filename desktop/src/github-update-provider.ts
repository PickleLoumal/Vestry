import { setTimeout as retryDelay } from 'node:timers/promises'
import type { OutgoingHttpHeaders } from 'node:http'
import { valid, prerelease } from 'semver'
import { CancellationError, CancellationToken, newError, parseXml,
  type CustomPublishOptions, type UpdateInfo } from 'builder-util-runtime'
import { BaseGitHubProvider, computeReleaseNotes } from 'electron-updater/out/providers/GitHubProvider'
import type { AppUpdater } from 'electron-updater'
import { parseUpdateInfo, resolveFiles, type ProviderRuntimeOptions } from 'electron-updater/out/providers/Provider'
import { getChannelFilename, newUrlFromBase } from 'electron-updater/out/util'
import { isTransientUpdateError } from './update-network'

type GitHubUpdateInfo = UpdateInfo & { tag: string }

/** Explicit channel metadata; shared upstream asset/blockmap and native install handling. */
export class ChannelGitHubProvider extends BaseGitHubProvider<GitHubUpdateInfo> {
  constructor(options: CustomPublishOptions, private readonly updater: AppUpdater, runtime: ProviderRuntimeOptions) {
    super({ ...options, provider: 'github', owner: options.owner, repo: options.repo }, 'github.com', runtime)
  }

  protected async httpRequest(url: URL, headers?: OutgoingHttpHeaders | null,
    cancellationToken = new CancellationToken()): Promise<string | null> {
    for (let attempt = 1; ; attempt++) {
      if (cancellationToken.cancelled) throw new CancellationError()
      try {
        const options = this.createRequestOptions(url, headers)
        options.timeout = 30_000
        return await this.executor.request(options, cancellationToken)
      } catch (error) {
        if (cancellationToken.cancelled || attempt >= 2 || !isTransientUpdateError(error)) throw error
        await retryDelay(1_000)
      }
    }
  }

  async getLatestVersion(): Promise<GitHubUpdateInfo> {
    const token = new CancellationToken()
    const basePath = `/${this.options.owner}/${this.options.repo}/releases`
    const channel = this.updater.channel || this.options.channel || 'latest'
    try {
      const feed = parseXml((await this.httpRequest(newUrlFromBase(`${basePath}.atom`, this.baseUrl),
        { accept: 'application/xml, application/atom+xml, text/xml, */*' }, token)) ?? '')
      const entries = feed.getElements('entry')
      const tagOf = (entry: typeof entries[number]) => /\/tag\/(v?[^/]+)$/.exec(entry.element('link').attribute('href'))?.[1]
      let tag: string | undefined
      if (this.updater.allowPrerelease) {
        // Retain the pinned provider's beta/alpha selection and skip business tags.
        for (const entry of entries) {
          const candidate = tagOf(entry)
          if (!candidate || !valid(candidate)) continue
          const candidateChannel = prerelease(candidate)?.[0]
          if ((['alpha', 'beta'].includes(channel) &&
               (candidateChannel === undefined || ['alpha', 'beta'].includes(String(candidateChannel))) &&
               !(channel === 'beta' && candidateChannel === 'alpha')) || candidateChannel === channel) {
            tag = candidate
            break
          }
        }
      } else {
        const latestUrl = this.options.host == null || this.options.host === 'github.com'
          ? newUrlFromBase(`${basePath}/latest`, this.baseUrl)
          : new URL(`${this.computeGithubBasePath(`/repos/${this.options.owner}/${this.options.repo}/releases`)}/latest`, this.baseApiUrl)
        tag = JSON.parse((await this.httpRequest(latestUrl, { Accept: 'application/json' }, token)) ?? '{}').tag_name
      }
      if (!tag || !valid(tag)) throw newError('No published app versions on GitHub', 'ERR_UPDATER_NO_PUBLISHED_VERSIONS')
      // The configured channel is authoritative, including when the chosen tag is a prerelease.
      const channelFile = getChannelFilename(this.getCustomChannelName(channel))
      const channelUrl = newUrlFromBase(`${basePath}/download/${tag}/${channelFile}`, this.baseUrl)
      const result = parseUpdateInfo(await this.httpRequest(channelUrl, undefined, token), channelFile, channelUrl)
      const release = entries.find(entry => tagOf(entry) === tag)
      if (release) {
        result.releaseName ??= release.elementValueOrEmpty('title')
        result.releaseNotes ??= computeReleaseNotes(this.updater.currentVersion, this.updater.fullChangelog, feed, release)
      }
      return { ...result, tag }
    } finally { token.dispose() }
  }

  resolveFiles(updateInfo: GitHubUpdateInfo) {
    return resolveFiles(updateInfo, this.baseUrl,
      file => `/${this.options.owner}/${this.options.repo}/releases/download/${updateInfo.tag}/${file.replace(/ /g, '-')}`)
  }
}
