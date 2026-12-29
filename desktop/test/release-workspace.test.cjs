const assert = require('node:assert/strict')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')

test('cleanup binds to the verified source and original attempt and preserves the cache', async t => {
  const { manageWorkspace } = await import('../scripts/release-workspace.mjs')
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'release volume '))
  t.after(() => fs.rmSync(root, { recursive: true, force: true }))
  const env = {
    GITHUB_ENV: path.join(root, 'env'),
    GITHUB_REPOSITORY: 'org/app',
    RELEASE_SOURCE_SHA: 'a'.repeat(40),
    RELEASE_CHANNEL: 'beta',
    RELEASE_RUN_ID: '123',
    RELEASE_RUN_ATTEMPT: '6',
  }
  await manageWorkspace('prepare', root, env)
  const state = path.join(root, 'state', 'org-app', env.RELEASE_SOURCE_SHA, 'beta')
  const receipt = path.join(state, 'notarization.json')
  const probes = path.join(root, 'probes', '123-6')
  const previous = path.join(root, 'probes', '123-5')
  fs.mkdirSync(previous)
  fs.writeFileSync(path.join(probes, 'diagnostic.log'), 'test')
  const output = fs.readFileSync(env.GITHUB_ENV, 'utf8').split('\n')
  assert.ok(output.includes('VESTRY_NOTARIZATION_STATE=' + receipt))
  assert.ok(output.includes('VESTRY_RELEASE_PROBE_ROOT=' + probes))
  const accepted = { sourceSha: env.RELEASE_SOURCE_SHA, releaseChannel: 'beta', status: 'Accepted', stapled: true }
  const cleanup = overrides => manageWorkspace('cleanup', root, { ...env, ...overrides })
  for (const change of [{ status: 'Submitted' }, { stapled: false }, { releaseChannel: 'stable' }, { sourceSha: 'b'.repeat(40) }]) {
    fs.writeFileSync(receipt, JSON.stringify({ ...accepted, ...change }))
    await assert.rejects(cleanup(), /incomplete|does not match/)
  }
  fs.writeFileSync(receipt, JSON.stringify(accepted))
  await assert.rejects(cleanup({ RELEASE_RUN_ATTEMPT: '6/../123-5' }), /identity/)
  fs.renameSync(probes, probes + '.saved')
  fs.symlinkSync(previous, probes, 'dir')
  await assert.rejects(cleanup(), /symlink/)
  assert.ok(fs.existsSync(receipt))
  fs.unlinkSync(probes)
  fs.renameSync(probes + '.saved', probes)
  await cleanup()
  await cleanup()
  assert.ok(!fs.existsSync(state))
  assert.ok(!fs.existsSync(probes))
  assert.ok(fs.existsSync(previous))
  assert.ok(fs.existsSync(path.join(root, 'cache', 'runtime')))
})

for (const interrupted of [false, true]) {
  test(interrupted ? 'next run reclaims only abandoned owned probes' : 'failure and cancellation keep diagnostics and recovery data', async t => {
    const { manageWorkspace } = await import('../scripts/release-workspace.mjs')
    const root = fs.mkdtempSync(path.join(os.tmpdir(), 'release interruption '))
    t.after(() => fs.rmSync(root, { recursive: true, force: true }))
    const env = {
      GITHUB_ENV: path.join(root, 'env'),
      GITHUB_REPOSITORY: 'org/app',
      RELEASE_SOURCE_SHA: 'b'.repeat(40),
      RELEASE_CHANNEL: 'beta',
      RELEASE_RUN_ID: '42',
      RELEASE_RUN_ATTEMPT: '2',
    }
    await manageWorkspace('prepare', root, env)
    const probe = path.join(root, 'probes/42-2')
    const state = path.join(root, 'state/org-app', env.RELEASE_SOURCE_SHA, 'beta')
    const bulky = ['Applications/Vestry.app', 'sparkle-installation.sparseimage',
      'u/Applications/Vestry.app', 'u/artifacts/baseline.zip', 'u/sparkle-ABC123/update.zip',
      'u/home/cache/updater/app.zip', 'u/home/fixture.key', 'u/home/pg/database']
    const keep = ['u/home/logs/vestry-backend.log', 'u/full-electron.log', 'u/upgrade-provenance.json',
      'u/full-update-report.json', 'u/baseline.json', '../41-1/Applications/Vestry.app',
      '../43-1/.pending-other-app', '../43-1/u/artifacts/app.zip', '../../cache/runtime/.complete',
      ...['notarization.json', 'notarization-log.json', 'Vestry.app.zip', 'notarization.json.packages/app.zip']
        .map(file => path.relative(probe, path.join(state, file)))]
    for (const file of [...bulky, ...keep]) {
      const target = path.join(probe, file)
      fs.mkdirSync(path.dirname(target), { recursive: true })
      fs.writeFileSync(target, 'fixture')
    }
    fs.symlinkSync(state, path.join(probe, 'u/home/linked'))
    fs.symlinkSync(probe, path.join(root, 'probes/44-1'))
    if (interrupted) {
      await manageWorkspace('prepare', root, { ...env, RELEASE_RUN_ATTEMPT: '3' })
    } else {
      await manageWorkspace('prune', root, env)
      await manageWorkspace('prune', root, env)
    }
    for (const file of bulky) assert.ok(!fs.existsSync(path.join(probe, file)), file)
    for (const file of keep) assert.equal(fs.readFileSync(path.join(probe, file), 'utf8'), 'fixture', file)
  })
}
