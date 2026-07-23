const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const test = require('node:test')

const {
  DEFAULT_DESKTOP_PREFERENCES,
  normalizeDesktopPreferences,
} = require('../dist/desktop-preferences.js')

test('menu bar defaults on and preserves an explicit opt-out', () => {
  assert.deepEqual(normalizeDesktopPreferences(null), DEFAULT_DESKTOP_PREFERENCES)
  assert.equal(normalizeDesktopPreferences({ menuBarEnabled: false }).menuBarEnabled, false)
  assert.equal(normalizeDesktopPreferences({ menuBarEnabled: 'false' }).menuBarEnabled, true)
})

test('menu bar uses Electron native Tray/Menu behind the trusted preload bridge', () => {
  const desktopRoot = path.resolve(__dirname, '..')
  const main = fs.readFileSync(path.join(desktopRoot, 'src/main.ts'), 'utf8')
  const preload = fs.readFileSync(path.join(desktopRoot, 'src/preload.ts'), 'utf8')

  assert.match(main, /new Tray\(/)
  assert.match(main, /Menu\.buildFromTemplate\(/)
  assert.match(main, /popUpContextMenu\(/)
  assert.match(main, /registerTrustedIpcHandler\('menu-bar:preferences:set'/)
  assert.match(preload, /ipcRenderer\.invoke\('menu-bar:preferences:set'/)
  assert.doesNotMatch(preload, /exposeInMainWorld\([^)]*ipcRenderer/)
})
