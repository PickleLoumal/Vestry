const { test } = require('node:test')
const assert = require('node:assert/strict')
const { spawnSync } = require('node:child_process')
const path = require('node:path')
const os = require('node:os')

const script = path.resolve(__dirname, '../scripts/e2e-full-update.mjs')
const probe = path.join(os.tmpdir(), 'vestry-location-contract')
const internal = path.join(os.homedir(), 'Applications', '.vestry-upgrade-contract')
function validate(app, overrides = {}, baseline = 'published') {
  const env = { ...process.env, ...overrides }
  delete env.SMOKE_ACCESS_TOKEN
  delete env.UPDATE_E2E_API_TOKEN
  const result = spawnSync(process.execPath, [script, app, path.join(probe, 'artifacts'),
    path.join(probe, 'home'), probe, '0.4.2', '0.4.21', 'quit', baseline], { env, encoding: 'utf8' })
  assert.equal(result.status, 1)
  return result.stderr
}
const enabled = { VESTRY_UPGRADE_INTERNAL_INSTALL: 'true', VESTRY_UPGRADE_APPLICATIONS: internal }

test('external installation continues to use the isolated probe without an exception', () => {
  assert.match(validate(path.join(probe, 'Applications/Vestry.app')),
    /Provide SMOKE_ACCESS_TOKEN/)
})
test('internal installation requires explicit opt-in and an owned Applications directory', () => {
  const app = path.join(internal, 'Vestry.app')
  assert.match(validate(app, { ...enabled, VESTRY_UPGRADE_INTERNAL_INSTALL: 'false' }), /Expected an isolated upgrade application/)
  assert.match(validate(app, enabled), /Provide SMOKE_ACCESS_TOKEN/)
  assert.match(validate(path.join(os.homedir(), 'Applications/Vestry.app'), enabled), /Expected an isolated upgrade application/)
})
test('the internal exception cannot apply to a synthetic fixture or arbitrary directory', () => {
  assert.match(validate(path.join(internal, 'Vestry.app'), enabled, 'fixture'), /Expected an isolated upgrade application/)
  const arbitrary = path.join(os.homedir(), 'Applications', 'existing-user-apps')
  assert.match(validate(path.join(arbitrary, 'Vestry.app'), { ...enabled, VESTRY_UPGRADE_APPLICATIONS: arbitrary }), /Expected an isolated upgrade application/)
})
