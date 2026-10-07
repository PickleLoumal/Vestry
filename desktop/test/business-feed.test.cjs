const assert = require('node:assert/strict')
const test = require('node:test')
const { GitHubProvider } = require('electron-updater/out/providers/GitHubProvider')
const { SemVer } = require('semver')

test('the installed GitHub updater skips business feeds and resolves full beta and stable apps', async () => {
  const tags = ['business-beta-0.2.97', 'business-stable-0.2.97', 'v0.2.98', 'v0.2.97']
  const atom = `<feed>${tags.map(tag => `<entry><title>${tag}</title><link href="https://github.com/PickleLoumal/Vestry-Releases/releases/tag/${tag}"/><content>Release</content></entry>`).join('')}</feed>`
  for (const allowPrerelease of [true, false]) {
    const requests = []
    const provider = new GitHubProvider({ owner: 'PickleLoumal', repo: 'Vestry-Releases', channel: allowPrerelease ? 'beta' : 'latest' },
      { allowPrerelease, channel: allowPrerelease ? 'beta' : 'latest', currentVersion: new SemVer('0.2.96'), fullChangelog: false },
      { platform: 'darwin', executor: { request: async options => {
        requests.push(options.path)
        return 'version: 0.2.98\nfiles:\n  - url: Vestry-0.2.98-arm64.zip\n    sha512: test\n'
      } } })
    provider.httpRequest = async url => url.pathname.endsWith('.atom') ? atom : JSON.stringify({ tag_name: 'v0.2.98' })
    const result = await provider.getLatestVersion()
    assert.equal(result.tag, 'v0.2.98')
    assert.equal(requests.length, 1)
    assert.match(requests[0], /\/v0\.2\.98\/(beta|latest)-mac\.yml$/)
  }
})
