const assert = require('node:assert/strict')
const path = require('node:path')
const { test } = require('node:test')
const { launchArguments, launchedPids } = require('../scripts/launch-dev-electron.cjs')
const executable = require('electron')
const desktop = path.resolve(__dirname, '..')

test('macOS launches the app bundle with its renderer configuration, without parent credentials', () => {
  const args = launchArguments({
    VESTRY_DESKTOP_DEV: '1',
    VESTRY_DESKTOP_RENDERER_URL: 'http://localhost:5173/overview',
    VESTRY_GMAIL_OAUTH_CLIENT_SECRET: 'private',
    __CFBundleIdentifier: 'com.apple.Terminal',
  }, '--vestry-dev-launch=test')
  assert.deepEqual(args.slice(0, 4), ['-n', '-W', '-a', path.resolve(executable, '../../..')])
  assert.ok(args.includes('VESTRY_DESKTOP_RENDERER_URL=http://localhost:5173/overview'))
  assert.ok(!args.some(value => value.includes('private') || value.includes('com.apple.Terminal')))
  assert.deepEqual(args.slice(-3), ['--args', desktop, '--vestry-dev-launch=test'])
})

test('watcher cleanup identifies only its own LaunchServices app, preserving other Electron apps', () => {
  const marker = '--vestry-dev-launch=this-launch'
  const listing = [
    `123 ${executable} ${desktop} ${marker}`,
    `124 ${executable} ${desktop} --vestry-dev-launch=another-launch`,
    `125 /usr/bin/open -n -W -a Electron.app --args ${desktop} ${marker}`,
    `126 ${executable} ${desktop} ${marker}-other`,
    '127 /Applications/Another.app/Contents/MacOS/Electron',
  ].join('\n')
  assert.deepEqual(launchedPids(listing, marker), [123])
})
