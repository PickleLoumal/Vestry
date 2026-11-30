import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

// Reuse the desktop's public configuration; never copy its credential-bearing
// optional integrations or any user session into the application bundle.
const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const source = JSON.parse(fs.readFileSync(process.argv[2] || path.join(root, 'desktop/config/app-config.json'), 'utf8'))
const config = {
  supabaseURL: source.supabaseUrl,
  publishableKey: source.supabasePublishableKey || source.supabaseAnonKey,
  gatewayURL: source.inference?.gatewayUrl,
}
for (const key of ['supabaseURL', 'gatewayURL']) {
  const url = new URL(config[key])
  if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw new Error(`Invalid ${key}`)
}
if (!config.publishableKey?.startsWith('sb_publishable_')) {
  const claims = JSON.parse(Buffer.from(config.publishableKey?.split('.')[1] || '', 'base64url').toString())
  if (claims.role !== 'anon') throw new Error('Only a publishable or anon key may be bundled')
}
const output = path.join(root, 'ios/VestryMobile/Resources/MobileCloudConfig.json')
fs.mkdirSync(path.dirname(output), { recursive: true })
fs.writeFileSync(output, `${JSON.stringify(config, null, 2)}\n`)
console.log('Prepared mobile public configuration')
