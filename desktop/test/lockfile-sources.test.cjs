const { test } = require('node:test')
const assert = require('node:assert/strict')

test('release sources allow only the exact shared contract link and npm registry', async () => {
  const { validateLockfileSources } = await import('../scripts/validate-lockfile-sources.mjs')
  const lock = (entry) => ({ packages: { 'node_modules/@vestry/runtime-contracts': entry } })
  assert.doesNotThrow(() => validateLockfileSources(lock({ link: true, resolved: '../packages/runtime-contracts' }), 'frontend/package-lock.json'))
  assert.doesNotThrow(() => validateLockfileSources(lock({ resolved: 'https://registry.npmjs.org/example/-/example-1.0.0.tgz' }), 'frontend/package-lock.json'))
  for (const entry of [
    { link: true, resolved: '../../outside' },
    { link: true, resolved: 'https://registry.npmjs.org/example' },
    { resolved: 'https://registry.npmjs.org.evil.example/package' },
    { resolved: 'file:../packages/runtime-contracts' },
  ]) assert.throws(() => validateLockfileSources(lock(entry), 'frontend/package-lock.json'), /untrusted source/)
  assert.throws(() => validateLockfileSources(lock({ link: true, resolved: '../packages/runtime-contracts' }), 'desktop/package-lock.json'), /untrusted source/)
  assert.throws(() => validateLockfileSources({ packages: { 'node_modules/other': { link: true, resolved: '../packages/runtime-contracts' } } }, 'frontend/package-lock.json'), /untrusted source/)
})
