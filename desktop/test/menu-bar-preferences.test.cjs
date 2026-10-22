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
  const repoRoot = path.resolve(desktopRoot, '..')
  const main = fs.readFileSync(path.join(desktopRoot, 'src/main.ts'), 'utf8')
  const updater = fs.readFileSync(path.join(desktopRoot, 'src/updater.ts'), 'utf8')
  const preload = fs.readFileSync(path.join(desktopRoot, 'src/preload.ts'), 'utf8')
  const app = fs.readFileSync(path.join(repoRoot, 'frontend/src/App.tsx'), 'utf8')

  assert.match(main, /new Tray\(/)
  assert.match(main, /Menu\.buildFromTemplate\(/)
  assert.match(main, /popUpContextMenu\(/)
  assert.match(main, /registerTrustedIpcHandler\('menu-bar:preferences:set'/)
  assert.match(main, /registerTrustedIpcHandler\('menu-bar:snapshot:update'/)
  assert.match(main, /label: 'Recent'/)
  assert.match(main, /label: 'More'/)
  assert.match(main, /label: 'Budget'/)
  assert.match(main, /label: 'Transactions'/)
  assert.match(main, /'Restart to Update' : 'Check for Updates…'/)
  assert.match(main, /enabled: manualUpdateCheck !== null/)
  assert.match(main, /else manualUpdateCheck\?\.\(\)/)
  assert.match(main, /manualUpdateCheck = controller\.checkForUpdates/)
  assert.match(updater, /checkForUpdates: \(\) => check\(true\)/)
  assert.match(updater, /You’re using the latest version of Vestry/)
  assert.ok(
    updater.indexOf('autoUpdater.channel = policy.feedChannel') <
      updater.indexOf('autoUpdater.allowDowngrade = policy.allowDowngrade')
  )
  assert.match(main, /sublabel: transaction\.accountName/)
  assert.match(main, /label: 'Quit Vestry',\s+accelerator: 'CommandOrControl\+Q'/)
  assert.match(preload, /ipcRenderer\.invoke\('menu-bar:preferences:set'/)
  assert.match(preload, /ipcRenderer\.invoke\('menu-bar:snapshot:update'/)
  assert.match(app, /<DesktopMenuBarBridge \/>/)
  assert.doesNotMatch(preload, /exposeInMainWorld\([^)]*ipcRenderer/)
})

test('menu bar artwork uses a portrait canvas with an exact Retina pair', () => {
  const desktopRoot = path.resolve(__dirname, '..')
  const standard = pngSize(path.join(desktopRoot, 'assets/vestry-menubar.png'))
  const retina = pngSize(path.join(desktopRoot, 'assets/vestry-menubar@2x.png'))

  assert.deepEqual(standard, { width: 14, height: 16 })
  assert.deepEqual(retina, { width: 28, height: 32 })
})

function pngSize(filename) {
  const png = fs.readFileSync(filename)
  assert.equal(png.toString('ascii', 1, 4), 'PNG')
  return {
    width: png.readUInt32BE(16),
    height: png.readUInt32BE(20),
  }
}
