'use strict'
const fs = require('node:fs')
const path = require('node:path')
const { execFileSync } = require('node:child_process')

module.exports = async function configureSparkle(context) {
  if (context.electronPlatformName !== 'darwin') return
  const key = process.env.SPARKLE_PUBLIC_KEY?.trim()
  if (!key || !/^[A-Za-z0-9+/]{43}=$/.test(key) || Buffer.from(key, 'base64').length !== 32) {
    throw new Error('SPARKLE_PUBLIC_KEY must contain the production Sparkle Ed25519 public key')
  }
  const app = path.join(context.appOutDir, `${context.packager.appInfo.productFilename}.app`)
  for (const relative of ['Contents/Resources/native/vestry-sparkle.node', 'Contents/Frameworks/Sparkle.framework/Sparkle']) {
    if (!fs.existsSync(path.join(app, relative))) throw new Error(`Missing Sparkle resource: ${relative}`)
  }
  const plist = path.join(app, 'Contents/Info.plist')
  const channel = process.env.RELEASE_CHANNEL ?? 'beta'
  if (!['beta', 'stable'].includes(channel)) throw new Error('Invalid Sparkle release channel')
  const values = {
    SUPublicEDKey: ['-string', key],
    SUFeedURL: ['-string', `https://github.com/PickleLoumal/Vestry-Releases/releases/download/channel-${channel}/appcast.xml`],
    SUEnableAutomaticChecks: ['-bool', 'YES'],
    SUAutomaticallyUpdate: ['-bool', 'YES'],
    SUScheduledCheckInterval: ['-integer', '3600'],
  }
  for (const [name, args] of Object.entries(values)) {
    execFileSync('plutil', ['-replace', name, ...args, plist], { stdio: 'pipe' })
  }
}
