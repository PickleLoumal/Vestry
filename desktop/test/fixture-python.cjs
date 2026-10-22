const { spawnSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

// Standard-library process fixtures work in both local and clean CI checkouts.
function fixturePython() {
  const candidates = [
    process.env.VESTRY_TEST_PYTHON,
    path.resolve(__dirname, '../../venv/bin/python'),
    'python3',
  ].filter(Boolean)
  for (const candidate of candidates) {
    const result = spawnSync(candidate, ['-I', '-B', '-c', 'import sys; assert sys.version_info.major == 3; print(sys.executable)'], {
      encoding: 'utf8', timeout: 5_000,
    })
    if (result.status === 0 && fs.existsSync(result.stdout.trim())) {
      return result.stdout.trim()
    }
  }
  throw new Error('Desktop fixtures require a working Python 3 interpreter')
}

module.exports = fixturePython
