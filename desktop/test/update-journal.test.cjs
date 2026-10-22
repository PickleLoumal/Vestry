const assert = require('node:assert/strict'), test = require('node:test')
const fs = require('node:fs'), os = require('node:os'), path = require('node:path')
const { recordPreparedUpdate, confirmUpdateBoot } = require('./source-module.cjs')('update-journal')
test('only the matching healthy bundle confirms an update, once', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-update-journal-')), file = path.join(dir, 'pending')
  try {
    recordPreparedUpdate(file, '1.1.0')
    assert.equal(confirmUpdateBoot(file, '1.0.0'), false)
    assert.ok(fs.existsSync(file))
    assert.equal(confirmUpdateBoot(file, '1.1.0'), true)
    assert.equal(confirmUpdateBoot(file, '1.1.0'), false)
  } finally { fs.rmSync(dir, { recursive: true, force: true }) }
})
