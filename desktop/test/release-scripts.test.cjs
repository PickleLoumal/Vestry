const assert = require('node:assert/strict')
const crypto = require('node:crypto')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const test = require('node:test')
const { pathToFileURL } = require('node:url')

async function loadScript(name) {
  return import(pathToFileURL(path.join(__dirname, '..', 'scripts', name)).href)
}

test('macOS signing discovers only Mach-O code with bounded inspection', async () => {
  const {
    createConcurrentCodesignExecutor,
    discoverSignTargets,
    isMachOMagic,
    mapWithConcurrency,
    requireInspectionConcurrency,
    requireSigningConcurrency,
  } = require('../scripts/sign-macos.cjs')
  let activeTasks = 0
  let maximumActiveTasks = 0

  await mapWithConcurrency(
    Array.from({ length: 24 }, (_, index) => index),
    3,
    async () => {
      activeTasks += 1
      maximumActiveTasks = Math.max(maximumActiveTasks, activeTasks)
      await new Promise((resolve) => setTimeout(resolve, 2))
      activeTasks -= 1
    }
  )

  assert.equal(maximumActiveTasks, 3)
  assert.equal(requireInspectionConcurrency(undefined), 64)
  assert.equal(requireInspectionConcurrency('16'), 16)
  assert.throws(() => requireInspectionConcurrency('0'), /between 1 and 256/)
  assert.throws(() => requireInspectionConcurrency('257'), /between 1 and 256/)
  assert.equal(requireSigningConcurrency(undefined), 4)
  assert.equal(requireSigningConcurrency('8'), 8)
  assert.throws(() => requireSigningConcurrency('0'), /between 1 and 8/)
  assert.throws(() => requireSigningConcurrency('9'), /between 1 and 8/)

  assert.equal(isMachOMagic(Buffer.from('cffaedfe', 'hex')), true)
  assert.equal(isMachOMagic(Buffer.from('cafebabe', 'hex')), true)
  assert.equal(isMachOMagic(Buffer.from('00000000', 'hex')), false)

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-scan-'))
  const framework = path.join(directory, 'Runtime.framework')
  fs.mkdirSync(framework)
  const executable = path.join(directory, 'python3')
  const library = path.join(framework, 'Runtime')
  const bytecode = path.join(directory, 'module.pyc')
  const text = path.join(directory, 'module.py')
  fs.writeFileSync(executable, Buffer.from('cffaedfe00000000', 'hex'))
  fs.writeFileSync(library, Buffer.from('cafebabe00000000', 'hex'))
  fs.writeFileSync(bytecode, Buffer.from('a70d0d0a00000000', 'hex'))
  fs.writeFileSync(text, 'print("not native code")\n')

  const scan = await discoverSignTargets(directory, { concurrency: 2 })

  assert.equal(scan.fileCount, 4)
  assert.equal(scan.machOCount, 2)
  assert.equal(scan.bundleCount, 1)
  assert.deepEqual(
    new Set(scan.targets),
    new Set([executable, library, framework])
  )
})

test('release signing keychain keeps certificate and keychain passwords separate', async () => {
  const {
    cleanupSigningKeychain,
    materializeCertificate,
    parseKeychainList,
    prepareSigningKeychain,
  } = await loadScript('prepare-macos-signing-keychain.mjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-keychain-'))
  const keychainPath = path.join(directory, 'release.keychain-db')
  const calls = []
  const runSecurity = async (args) => {
    calls.push(args)
    if (args[0] === 'list-keychains' && !args.includes('-s')) {
      return '    "/Users/runner/Library/Keychains/login.keychain-db"\n'
    }
    return ''
  }
  const certificateLink = `data:application/x-pkcs12;base64,${Buffer.from(
    'p12 certificate'
  ).toString('base64')}`

  assert.deepEqual(
    parseKeychainList('  "/a/login.keychain-db"\n  "/b/build.keychain-db"\n'),
    ['/a/login.keychain-db', '/b/build.keychain-db']
  )
  await prepareSigningKeychain({
    certificateLink,
    certificatePassword: 'certificate-password',
    keychainPath,
    passwordFactory: () => 'random-keychain-password',
    runSecurity,
  })

  assert.equal(
    fs.readFileSync(`${keychainPath}.p12`, 'utf8'),
    'p12 certificate'
  )
  assert.equal(fs.statSync(`${keychainPath}.p12`).mode & 0o777, 0o600)
  const imported = calls.find(([command]) => command === 'import')
  const partitioned = calls.find(
    ([command]) => command === 'set-key-partition-list'
  )
  assert.equal(imported[imported.indexOf('-P') + 1], 'certificate-password')
  assert.equal(
    partitioned[partitioned.indexOf('-k') + 1],
    'random-keychain-password'
  )
  assert.equal(partitioned.includes('certificate-password'), false)
  assert.deepEqual(calls.at(-1), [
    'list-keychains',
    '-d',
    'user',
    '-s',
    keychainPath,
    '/Users/runner/Library/Keychains/login.keychain-db',
  ])

  calls.length = 0
  await cleanupSigningKeychain(keychainPath, { runSecurity })
  assert.deepEqual(calls[0], [
    'list-keychains',
    '-d',
    'user',
    '-s',
    '/Users/runner/Library/Keychains/login.keychain-db',
  ])
  assert.deepEqual(calls[1], ['delete-keychain', keychainPath])
  assert.equal(fs.existsSync(`${keychainPath}.p12`), false)
  assert.equal(fs.existsSync(`${keychainPath}.search-list.json`), false)

  fs.writeFileSync(
    `${keychainPath}.search-list.json`,
    JSON.stringify({ keychains: ['/Users/runner/login.keychain-db'] })
  )
  fs.writeFileSync(`${keychainPath}.p12`, 'certificate')
  await assert.rejects(
    cleanupSigningKeychain(keychainPath, {
      runSecurity: async ([command]) => {
        if (command === 'list-keychains') throw new Error('restore failed')
        return ''
      },
    }),
    /Unable to restore the macOS keychain search list/
  )
  assert.equal(fs.existsSync(`${keychainPath}.p12`), false)
  assert.equal(fs.existsSync(`${keychainPath}.search-list.json`), true)

  const copied = path.join(directory, 'copied.p12')
  await materializeCertificate(`file://${copied}`, path.join(directory, 'nope.p12'))
    .then(() => assert.fail('missing source should fail'))
    .catch((error) => assert.match(error.message, /not a file/))
})

test('macOS signing runs independent leaf binaries concurrently before bundles', async () => {
  const { createConcurrentCodesignExecutor } = require('../scripts/sign-macos.cjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-parallel-'))
  const bundle = path.join(directory, 'Runtime.framework')
  fs.mkdirSync(bundle)
  const leaves = Array.from({ length: 7 }, (_, index) => {
    const file = path.join(bundle, `leaf-${index}.dylib`)
    fs.writeFileSync(file, 'native')
    return file
  })
  let active = 0
  let maximumActive = 0
  const completed = []
  const fakeExec = async (_command, args) => {
    const target = args.at(-1)
    active += 1
    maximumActive = Math.max(maximumActive, active)
    await new Promise((resolve) => setTimeout(resolve, 3))
    active -= 1
    completed.push(target)
    return ''
  }
  const execute = createConcurrentCodesignExecutor(fakeExec, {
    concurrency: 3,
  })

  for (const leaf of leaves) {
    await execute('codesign', ['--sign', 'identity', '--force', leaf])
  }
  assert.deepEqual(completed, [])

  await execute('codesign', ['--sign', 'identity', '--force', bundle])

  assert.equal(maximumActive, 3)
  assert.deepEqual(new Set(completed.slice(0, -1)), new Set(leaves))
  assert.equal(completed.at(-1), bundle)
})

for (const message of ['The timestamp service is not available.', 'A timestamp was expected but was not found.']) {
test(`macOS signing retries timestamp failure: ${message}`, async () => {
  const {
    createConcurrentCodesignExecutor,
    isTimestampServiceUnavailable,
  } = require('../scripts/sign-macos.cjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-timestamp-'))
  const leaf = path.join(directory, 'native.dylib')
  const bundle = path.join(directory, 'Runtime.framework')
  fs.writeFileSync(leaf, 'native')
  fs.mkdirSync(bundle)
  const attempts = new Map()
  const waits = []
  const fakeExec = async (_command, args) => {
    const target = args.at(-1)
    const attempt = (attempts.get(target) ?? 0) + 1
    attempts.set(target, attempt)
    assert.equal(args.includes('--timestamp'), true)
    if (target === leaf && attempt < 3) {
      throw Object.assign(new Error('codesign failed'), { stderr: `${leaf}: ${message}` })
    }
    return ''
  }
  const execute = createConcurrentCodesignExecutor(fakeExec, {
    concurrency: 1,
    sleep: async (duration) => waits.push(duration),
    timestampRetryDelaysMs: [10, 20, 30],
  })

  await execute('codesign', [
    '--sign',
    'identity',
    '--timestamp',
    '--force',
    leaf,
  ])
  await execute('codesign', [
    '--sign',
    'identity',
    '--timestamp',
    '--force',
    bundle,
  ])

  assert.equal(attempts.get(leaf), 3)
  assert.equal(attempts.get(bundle), 1)
  assert.deepEqual(waits, [10, 20])
  assert.equal(
    isTimestampServiceUnavailable(
      new Error('The timestamp service is not available.')
    ),
    true
  )
  assert.equal(isTimestampServiceUnavailable(new Error('bad entitlement')), false)
})
}

test('macOS signing bounds missing-timestamp retries for an explicit timestamp URL', async (t) => {
  const { createConcurrentCodesignExecutor } = require('../scripts/sign-macos.cjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-retry-bound-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const leaf = path.join(directory, 'native.dylib')
  fs.writeFileSync(leaf, 'native')
  let attempts = 0
  const waits = []
  const execute = createConcurrentCodesignExecutor(async (_command, args) => {
    attempts++
    assert.ok(args.includes('--timestamp=http://timestamp.apple.com/ts01'))
    throw new Error('A timestamp was expected but was not found.')
  }, { concurrency: 1, sleep: async ms => waits.push(ms), timestampRetryDelaysMs: [10, 20] })
  await execute('codesign', ['--sign', 'identity', '--timestamp=http://timestamp.apple.com/ts01', leaf])
  await assert.rejects(execute('codesign', ['--verify', directory]), /timestamp was expected/)
  assert.equal(attempts, 3)
  assert.deepEqual(waits, [10, 20])
})

test('macOS signing does not retry non-transient signature failures', async () => {
  const { createConcurrentCodesignExecutor } = require('../scripts/sign-macos.cjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-permanent-'))
  const leaf = path.join(directory, 'native.dylib')
  const bundle = path.join(directory, 'Runtime.framework')
  fs.writeFileSync(leaf, 'native')
  fs.mkdirSync(bundle)
  let attempts = 0
  const execute = createConcurrentCodesignExecutor(
    async () => {
      attempts += 1
      throw new Error('bad entitlement')
    },
    {
      concurrency: 1,
      sleep: async () => assert.fail('permanent failures must not sleep'),
      timestampRetryDelaysMs: [10, 20, 30],
    }
  )

  await execute('codesign', [
    '--sign',
    'identity',
    '--timestamp',
    '--force',
    leaf,
  ])
  await assert.rejects(
    execute('codesign', [
      '--sign',
      'identity',
      '--timestamp',
      '--force',
      bundle,
    ]),
    /bad entitlement/
  )
  assert.equal(attempts, 1)
})

test('macOS signing drains active leaves but stops scheduling after a failure', async (t) => {
  const { createConcurrentCodesignExecutor } = require('../scripts/sign-macos.cjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-sign-failure-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const bundle = path.join(directory, 'Runtime.framework')
  fs.mkdirSync(bundle)
  const leaves = Array.from({ length: 4 }, (_, index) => {
    const file = path.join(bundle, `leaf-${index}.dylib`)
    fs.writeFileSync(file, 'native')
    return file
  })
  const attempted = []
  let finishActive
  const active = new Promise(resolve => { finishActive = resolve })
  let failed
  const failureObserved = new Promise(resolve => { failed = resolve })
  let activeFinished = false
  const fakeExec = async (_command, args) => {
    const target = args.at(-1)
    attempted.push(target)
    if (target === leaves[0]) { await active; activeFinished = true }
    if (target === leaves[1]) { failed(); throw new Error('leaf signature failed') }
    return ''
  }
  const execute = createConcurrentCodesignExecutor(fakeExec, {
    concurrency: 2,
  })

  for (const leaf of leaves) {
    await execute('codesign', ['--sign', 'identity', '--force', leaf])
  }

  let settled = false
  const signing = execute('codesign', ['--sign', 'identity', '--force', bundle])
  const rejected = assert.rejects(signing, /leaf signature failed/).then(() => { settled = true })
  await failureObserved
  await new Promise(resolve => setImmediate(resolve))
  assert.equal(settled, false)
  assert.deepEqual(attempted, leaves.slice(0, 2))
  finishActive()
  await rejected
  assert.equal(activeFinished, true)
  assert.deepEqual(attempted, leaves.slice(0, 2))
  assert.equal(attempted.includes(bundle), false)
})

test('macOS notarization polling reports progress and accepts only terminal success', async () => {
  const {
    NotarizationStatusError,
    parseNotaryJson,
    requireApiCredentials,
    requireBoundedInteger,
    waitForNotarization,
  } = await loadScript('notarize-macos.mjs')

  assert.deepEqual(requireApiCredentials({
    APPLE_API_KEY: '/tmp/AuthKey.p8',
    APPLE_API_KEY_ID: 'KEY123',
    APPLE_API_ISSUER: 'issuer-id',
  }), {
    key: '/tmp/AuthKey.p8',
    keyId: 'KEY123',
    issuer: 'issuer-id',
  })
  assert.throws(
    () => requireApiCredentials({ APPLE_API_KEY: '/tmp/AuthKey.p8' }),
    /keyId, issuer/
  )
  assert.equal(
    requireBoundedInteger('timeout', undefined, 45, { minimum: 5, maximum: 60 }),
    45
  )
  assert.throws(
    () => requireBoundedInteger('timeout', '4', 45, { minimum: 5, maximum: 60 }),
    /between 5 and 60/
  )
  assert.deepEqual(parseNotaryJson('{"id":"submission"}', 'submit'), {
    id: 'submission',
  })
  assert.throws(() => parseNotaryJson('not-json', 'submit'), /invalid JSON/)

  let currentTime = 0
  const statuses = ['In Progress', 'In Progress', 'Accepted']
  const updates = []
  const accepted = await waitForNotarization({
    submissionId: 'submission-id',
    timeoutMs: 10_000,
    pollIntervalMs: 1_000,
    now: () => currentTime,
    sleep: async (duration) => {
      currentTime += duration
    },
    queryStatus: async () => ({ status: statuses.shift() }),
    onUpdate: async (update) => updates.push(update),
  })

  assert.equal(accepted.status, 'Accepted')
  assert.equal(accepted.pollCount, 3)
  assert.deepEqual(
    updates.map((update) => update.status),
    ['In Progress', 'In Progress', 'Accepted']
  )

  await assert.rejects(
    waitForNotarization({
      submissionId: 'invalid-id',
      timeoutMs: 10_000,
      pollIntervalMs: 1_000,
      queryStatus: async () => ({ status: 'Invalid' }),
    }),
    (error) =>
      error instanceof NotarizationStatusError &&
      error.submissionId === 'invalid-id' &&
      error.status === 'Invalid'
  )
})

test('macOS notarization polling bounds transient failures and total wait', async () => {
  const { NotarizationTimeoutError, waitForNotarization } = await loadScript(
    'notarize-macos.mjs'
  )
  let currentTime = 0
  let attempts = 0
  const recovered = await waitForNotarization({
    submissionId: 'recovered-id',
    timeoutMs: 10_000,
    pollIntervalMs: 1_000,
    now: () => currentTime,
    sleep: async (duration) => {
      currentTime += duration
    },
    queryStatus: async () => {
      attempts += 1
      if (attempts < 3) throw new Error('temporary network failure')
      return { status: 'Accepted' }
    },
  })
  assert.equal(recovered.status, 'Accepted')
  assert.equal(attempts, 3)

  currentTime = 0
  await assert.rejects(
    waitForNotarization({
      submissionId: 'timeout-id',
      timeoutMs: 2_000,
      pollIntervalMs: 1_000,
      now: () => currentTime,
      sleep: async (duration) => {
        currentTime += duration
      },
      queryStatus: async () => ({ status: 'In Progress' }),
    }),
    (error) =>
      error instanceof NotarizationTimeoutError &&
      error.submissionId === 'timeout-id' &&
      error.status === 'In Progress'
  )

  await assert.rejects(
    waitForNotarization({
      submissionId: 'offline-id',
      timeoutMs: 10_000,
      pollIntervalMs: 1,
      sleep: async () => {},
      queryStatus: async () => {
        throw new Error('offline')
      },
    }),
    /failed 3 consecutive times/
  )
})

test('macOS notarization records the submission before stapling the accepted app', async () => {
  const { notarizeMacApp } = await loadScript('notarize-macos.mjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-notarize-'))
  const appPath = path.join(directory, 'release', 'mac-arm64', 'Vestry.app')
  const statePath = path.join(directory, 'release', 'notarization.json')
  const keyPath = path.join(directory, 'AuthKey.p8')
  fs.mkdirSync(appPath, { recursive: true })
  fs.writeFileSync(keyPath, 'test-key')
  const invocations = []
  const execute = async (command, args, options = {}) => {
    invocations.push({ command, args, options })
    if (command === 'ditto') {
      fs.writeFileSync(args.at(-1), 'signed app archive')
      return { stdout: '', stderr: '' }
    }
    if (args[1] === 'submit') {
      return {
        stdout: JSON.stringify({ id: 'submission-id', status: 'Submitted' }),
        stderr: '',
      }
    }
    if (args[1] === 'info') {
      return {
        stdout: JSON.stringify({ id: 'submission-id', status: 'Accepted' }),
        stderr: '',
      }
    }
    return { stdout: '', stderr: '' }
  }

  const result = await notarizeMacApp({
    appPath,
    environment: {
      APPLE_API_KEY: keyPath,
      APPLE_API_KEY_ID: 'KEY123',
      APPLE_API_ISSUER: 'issuer-id',
      VESTRY_NOTARIZATION_STATE: statePath,
    },
    execute,
  })

  assert.equal(result.submissionId, 'submission-id')
  assert.equal(result.status, 'Accepted')
  assert.equal(result.stapled, true)
  assert.deepEqual(
    invocations.map(({ command, args }) => [command, args[0], args[1]]),
    [
      ['ditto', '-c', '-k'],
      ['xcrun', 'notarytool', 'submit'],
      ['xcrun', 'notarytool', 'info'],
      ['xcrun', 'stapler', 'staple'],
      ['xcrun', 'stapler', 'validate'],
    ]
  )
  const submitArgs = invocations[1].args
  assert.equal(submitArgs.includes('--no-wait'), true)
  assert.equal(submitArgs.includes('--wait'), false)
  assert.equal(invocations[1].options.timeoutMs, 0)
  const archiveArgs = invocations[0].args
  assert.equal(archiveArgs.includes('--norsrc'), true)
  assert.equal(archiveArgs.includes('--sequesterRsrc'), false)
  const receipt = JSON.parse(fs.readFileSync(statePath, 'utf8'))
  assert.equal(receipt.submissionId, 'submission-id')
  assert.equal(receipt.status, 'Accepted')
  assert.equal(receipt.stapled, true)
  assert.match(receipt.archiveSha256, /^[0-9a-f]{64}$/)
})

test('macOS notarization preserves the pending Apple status after a local timeout', async () => {
  const { NotarizationTimeoutError, notarizeMacApp } = await loadScript(
    'notarize-macos.mjs'
  )
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-notarize-timeout-'))
  const appPath = path.join(directory, 'release', 'mac-arm64', 'Vestry.app')
  const statePath = path.join(directory, 'release', 'notarization.json')
  const keyPath = path.join(directory, 'AuthKey.p8')
  fs.mkdirSync(appPath, { recursive: true })
  fs.writeFileSync(keyPath, 'test-key')
  let currentTime = 0
  const invocations = []
  const execute = async (command, args) => {
    invocations.push({ command, args })
    if (command === 'ditto') {
      fs.writeFileSync(args.at(-1), 'signed app archive')
      return { stdout: '', stderr: '' }
    }
    if (args[1] === 'submit') {
      return {
        stdout: JSON.stringify({ id: 'pending-id', status: 'Submitted' }),
        stderr: '',
      }
    }
    if (args[1] === 'info') {
      return {
        stdout: JSON.stringify({ id: 'pending-id', status: 'In Progress' }),
        stderr: '',
      }
    }
    return { stdout: '', stderr: '' }
  }

  await assert.rejects(
    notarizeMacApp({
      appPath,
      environment: {
        APPLE_API_KEY: keyPath,
        APPLE_API_KEY_ID: 'KEY123',
        APPLE_API_ISSUER: 'issuer-id',
        VESTRY_NOTARIZATION_STATE: statePath,
        VESTRY_NOTARIZATION_TIMEOUT_MINUTES: '5',
        VESTRY_NOTARIZATION_POLL_SECONDS: '300',
      },
      execute,
      now: () => currentTime,
      sleep: async (duration) => {
        currentTime += duration
      },
    }),
    (error) =>
      error instanceof NotarizationTimeoutError &&
      error.submissionId === 'pending-id'
  )

  const receipt = JSON.parse(fs.readFileSync(statePath, 'utf8'))
  assert.equal(receipt.submissionId, 'pending-id')
  assert.equal(receipt.status, 'In Progress')
  assert.equal(receipt.monitoringStatus, 'Timed Out')
  assert.match(receipt.error, /submission remains active/)
  assert.equal(receipt.logPath, null)
  assert.equal(
    invocations.some(({ args }) => args[1] === 'log'),
    false
  )
})

test('macOS notarization restores the signed App and resumes the same submission', async () => {
  const {
    cleanupNotarizationState,
    notarizeMacApp,
    restorePersistedNotarizationApp,
  } = await loadScript('notarize-macos.mjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-notarize-resume-'))
  const stateDirectory = path.join(directory, 'state', 'source-sha', 'beta')
  const appPath = path.join(directory, 'workspace', 'release', 'mac-arm64', 'Vestry.app')
  const statePath = path.join(stateDirectory, 'notarization.json')
  const archivePath = path.join(stateDirectory, 'Vestry.app.zip')
  const keyPath = path.join(directory, 'AuthKey.p8')
  const githubEnvironmentPath = path.join(directory, 'github-env')
  const githubOutputPath = path.join(directory, 'github-output')
  const archiveContents = 'persisted signed app archive'
  fs.mkdirSync(stateDirectory, { recursive: true })
  fs.writeFileSync(archivePath, archiveContents)
  fs.writeFileSync(keyPath, 'test-key')
  fs.writeFileSync(
    statePath,
    JSON.stringify({
      schemaVersion: 2,
      app: 'Vestry.app',
      sourceSha: 'source-sha',
      releaseChannel: 'beta',
      status: 'Failed',
      submissionId: 'persisted-submission-id',
      archiveSha256: crypto
        .createHash('sha256')
        .update(archiveContents)
        .digest('hex'),
    })
  )

  const invocations = []
  const execute = async (command, args, options = {}) => {
    invocations.push({ command, args, options })
    if (command === 'ditto' && args[0] === '-x') {
      fs.mkdirSync(path.join(args.at(-1), 'Vestry.app'), { recursive: true })
      return { stdout: '', stderr: '' }
    }
    if (command === 'ditto' && args.length === 2) {
      fs.mkdirSync(args[1], { recursive: true })
      return { stdout: '', stderr: '' }
    }
    if (args[1] === 'info') {
      return {
        stdout: JSON.stringify({
          id: 'persisted-submission-id',
          status: 'Accepted',
        }),
        stderr: '',
      }
    }
    return { stdout: '', stderr: '' }
  }
  const environment = {
    APPLE_API_KEY: keyPath,
    APPLE_API_KEY_ID: 'KEY123',
    APPLE_API_ISSUER: 'issuer-id',
    VESTRY_NOTARIZATION_STATE: statePath,
    VESTRY_NOTARIZATION_ARCHIVE: archivePath,
    VESTRY_NOTARIZATION_SOURCE_SHA: 'source-sha',
    VESTRY_NOTARIZATION_CHANNEL: 'beta',
    GITHUB_ENV: githubEnvironmentPath,
    GITHUB_OUTPUT: githubOutputPath,
  }

  await restorePersistedNotarizationApp({
    appPath,
    environment,
    execute,
  })
  assert.match(
    fs.readFileSync(githubEnvironmentPath, 'utf8'),
    /VESTRY_NOTARIZATION_APP_ALREADY_RESTORED=1/
  )
  environment.VESTRY_NOTARIZATION_APP_ALREADY_RESTORED = '1'

  const result = await notarizeMacApp({
    appPath,
    environment,
    execute,
  })

  assert.equal(result.submissionId, 'persisted-submission-id')
  assert.equal(result.status, 'Accepted')
  assert.equal(result.stapled, true)
  assert.equal(
    invocations.some(({ args }) => args[1] === 'submit'),
    false
  )
  assert.equal(
    invocations.filter(
      ({ command, args }) => command === 'ditto' && args[0] === '-x'
    ).length,
    1
  )
  assert.equal(
    invocations.some(
      ({ command, args }) => command === 'codesign' && args[0] === '--verify'
    ),
    true
  )
  assert.equal(
    invocations.some(({ args }) => args[1] === 'info'),
    true
  )

  fs.mkdirSync(statePath + '.packages')
  fs.writeFileSync(statePath + '.packages/receipt.json', '{}')
  assert.equal(
    await cleanupNotarizationState({ appPath, environment }),
    true
  )
  assert.equal(fs.existsSync(stateDirectory), false)
})

test('lockfile audit keeps dev scope explicit and decodes mislabeled gzip responses', async () => {
  const {
    advisoriesAtOrAbove,
    auditPackageLock,
    buildBulkAdvisoryPayload,
    decodeBulkAdvisoryResponse,
  } = await loadScript('audit-package-lock.mjs')
  const lockfile = {
    lockfileVersion: 3,
    packages: {
      '': { name: '@vestry/desktop', version: '0.1.63' },
      'node_modules/runtime-package': { version: '1.0.0' },
      'node_modules/dev-package': { version: '2.0.0', dev: true },
      'node_modules/@scope/tool': { version: '3.0.0', dev: true },
      'node_modules/runtime-package/node_modules/shared': { version: '4.0.0' },
      'node_modules/dev-package/node_modules/shared': { version: '4.1.0', dev: true },
    },
  }

  assert.deepEqual(buildBulkAdvisoryPayload(lockfile, { omitDev: true }), {
    'runtime-package': ['1.0.0'],
    shared: ['4.0.0'],
  })
  assert.deepEqual(buildBulkAdvisoryPayload(lockfile), {
    '@scope/tool': ['3.0.0'],
    'dev-package': ['2.0.0'],
    'runtime-package': ['1.0.0'],
    shared: ['4.0.0', '4.1.0'],
  })

  const report = {
    'dev-package': [
      {
        severity: 'critical',
        title: 'Critical dev advisory',
        url: 'https://github.com/advisories/example',
      },
    ],
    shared: [{ severity: 'moderate', title: 'Moderate advisory' }],
  }
  const compressed = require('node:zlib').gzipSync(JSON.stringify(report))
  assert.deepEqual(decodeBulkAdvisoryResponse(compressed), report)
  assert.deepEqual(advisoriesAtOrAbove(report, 'critical'), [
    {
      packageName: 'dev-package',
      severity: 'critical',
      title: 'Critical dev advisory',
      url: 'https://github.com/advisories/example',
    },
  ])
  assert.throws(
    () => advisoriesAtOrAbove({ package: [{ severity: 'unknown' }] }, 'high'),
    /unknown severity/
  )

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-lock-audit-'))
  const lockPath = path.join(directory, 'package-lock.json')
  fs.writeFileSync(lockPath, JSON.stringify(lockfile))
  let capturedRequest
  const result = await auditPackageLock({
    lockPath,
    minimumSeverity: 'critical',
    fetchImplementation: async (url, options) => {
      capturedRequest = { url, options }
      return {
        ok: true,
        status: 200,
        arrayBuffer: async () => compressed,
      }
    },
  })

  assert.equal(
    capturedRequest.url,
    'https://registry.npmjs.org/-/npm/v1/security/advisories/bulk'
  )
  assert.equal(capturedRequest.options.headers['accept-encoding'], 'identity')
  assert.deepEqual(JSON.parse(capturedRequest.options.body), buildBulkAdvisoryPayload(lockfile))
  assert.equal(result.packageCount, 4)
  assert.deepEqual(result.findings, advisoriesAtOrAbove(report, 'critical'))
})

test('release version synchronization updates every derived version', async () => {
  const { checkReleaseVersion, syncReleaseVersion } = await loadScript(
    'sync-release-version.mjs'
  )
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-version-'))
  fs.mkdirSync(path.join(directory, 'desktop'))
  fs.writeFileSync(path.join(directory, 'VERSION'), '0.0.0\n')
  fs.writeFileSync(
    path.join(directory, 'pyproject.toml'),
    '[project]\nname = "vestry"\nversion = "0.0.0"\n'
  )
  fs.writeFileSync(
    path.join(directory, 'uv.lock'),
    '[[package]]\nname = "vestry"\nversion = "0.0.0"\n'
  )
  fs.mkdirSync(path.join(directory, 'vestry'))
  fs.writeFileSync(
    path.join(directory, 'vestry', '_version.py'),
    '__version__ = "0.0.0"\n'
  )
  fs.writeFileSync(
    path.join(directory, 'desktop', 'package.json'),
    JSON.stringify({ name: 'desktop', version: '0.0.0' })
  )
  fs.writeFileSync(
    path.join(directory, 'desktop', 'package-lock.json'),
    JSON.stringify({ version: '0.0.0', packages: { '': { version: '0.0.0' } } })
  )

  syncReleaseVersion('1.2.3-beta.4', directory)

  assert.equal(fs.readFileSync(path.join(directory, 'VERSION'), 'utf8').trim(), '1.2.3-beta.4')
  assert.equal(
    JSON.parse(fs.readFileSync(path.join(directory, 'desktop', 'package.json'))).version,
    '1.2.3-beta.4'
  )
  const lock = JSON.parse(
    fs.readFileSync(path.join(directory, 'desktop', 'package-lock.json'))
  )
  assert.equal(lock.version, '1.2.3-beta.4')
  assert.equal(lock.packages[''].version, '1.2.3-beta.4')
  assert.match(fs.readFileSync(path.join(directory, 'pyproject.toml'), 'utf8'), /1\.2\.3-beta\.4/)
  assert.match(fs.readFileSync(path.join(directory, 'uv.lock'), 'utf8'), /1\.2\.3-beta\.4/)
  assert.match(
    fs.readFileSync(path.join(directory, 'vestry', '_version.py'), 'utf8'),
    /1\.2\.3-beta\.4/
  )
  assert.doesNotThrow(() => checkReleaseVersion('1.2.3-beta.4', directory))
  assert.throws(() => checkReleaseVersion('1.2.4', directory), /does not match/)
})

test('public app config is built from independent validated release values', async () => {
  const { buildPublicAppConfig, writePublicAppConfig } = await loadScript(
    'prepare-public-app-config.mjs'
  )
  const environment = {
    RELEASE_CHANNEL: 'beta',
    VITE_SUPABASE_URL: 'https://vestry.supabase.co',
    VITE_SUPABASE_PUBLISHABLE_KEY: 'sb_publishable_test',
    VITE_SENTRY_DSN: 'https://renderer@o123.ingest.de.sentry.io/1',
    SENTRY_DESKTOP_DSN: 'https://desktop@o123.ingest.de.sentry.io/2',
    SENTRY_SIDECAR_DSN: 'https://sidecar@o123.ingest.de.sentry.io/3',
    VESTRY_PROMPT_BUNDLE_URL: 'https://vestry-prompts.test.workers.dev/runtime/prompts',
    VESTRY_INFERENCE_GATEWAY_URL: 'https://vestry-inference.test.workers.dev',
    OPENAI_API_KEY: 'must-not-be-packaged',
    LANGFUSE_SECRET_KEY: 'must-not-be-packaged',
  }

  const config = buildPublicAppConfig(environment)

  assert.equal(config.supabaseUrl, environment.VITE_SUPABASE_URL)
  assert.equal(
    config.supabasePublishableKey,
    environment.VITE_SUPABASE_PUBLISHABLE_KEY
  )
  assert.deepEqual(config.inference, { gatewayUrl: environment.VESTRY_INFERENCE_GATEWAY_URL })
  assert.throws(() => buildPublicAppConfig({ ...environment, VESTRY_INFERENCE_GATEWAY_URL: undefined }), /VESTRY_INFERENCE_GATEWAY_URL is required/)
  assert.throws(() => buildPublicAppConfig({ ...environment, VESTRY_INFERENCE_GATEWAY_URL: 'https://user:secret@host.test/' }), /credential-free/)
  assert.equal('feedback' in config, false)
  assert.deepEqual(config.prompts, { bundleUrl: environment.VESTRY_PROMPT_BUNDLE_URL, label: 'production' })
  assert.equal(JSON.stringify(config).includes('must-not-be-packaged'), false)
  assert.throws(() => buildPublicAppConfig({ ...environment, VESTRY_PROMPT_BUNDLE_URL: 'http://insecure.test/runtime/prompts' }), /must use HTTPS/)
  assert.throws(() => buildPublicAppConfig({ ...environment, VESTRY_PROMPT_BUNDLE_URL: 'https://user:secret@host.test/runtime/prompts' }), /credential-free/)
  assert.deepEqual(config.sentry, {
    enabled: true,
    desktopDsn: environment.SENTRY_DESKTOP_DSN,
    sidecarDsn: environment.SENTRY_SIDECAR_DSN,
    environment: 'beta',
  })
  assert.deepEqual(config.updates, {
    enabled: true,
    checkIntervalMinutes: 60,
    channel: 'beta',
  })

  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-app-config-'))
  const output = path.join(directory, 'config', 'app-config.json')
  writePublicAppConfig(output, environment)
  assert.deepEqual(JSON.parse(fs.readFileSync(output, 'utf8')), config)
  assert.equal(fs.statSync(output).mode & 0o777, 0o600)

  assert.throws(
    () =>
      buildPublicAppConfig({
        ...environment,
        SENTRY_SIDECAR_DSN: 'https://sidecar@o456.ingest.de.sentry.io/3',
      }),
    /Sentry DSNs must share one DE ingestion host/
  )
  assert.throws(
    () => buildPublicAppConfig({ ...environment, SENTRY_SIDECAR_DSN: 'https://other-key@o123.ingest.de.sentry.io/1/' }),
    /distinct Sentry project IDs/
  )
  assert.throws(
    () => buildPublicAppConfig({ ...environment, SENTRY_SIDECAR_DSN: 'https://o123.ingest.de.sentry.io/3' }),
    /public key and numeric project ID/
  )
  assert.throws(
    () =>
      buildPublicAppConfig({
        ...environment,
        VITE_SUPABASE_PUBLISHABLE_KEY: 'broken\nkey',
      }),
    /must not contain control characters/
  )
})

test('update manifest pins version, checksum, rollout and complete native release notes', async t => {
  const { prepareUpdateManifest } = await loadScript('prepare-update-manifest.mjs')
  const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-update-'))
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }))
  const artifactName = 'Vestry-1.2.3-arm64.zip'
  const artifact = path.join(directory, artifactName)
  fs.writeFileSync(artifact, 'signed update archive')
  const sha512 = crypto.createHash('sha512').update(fs.readFileSync(artifact)).digest('base64')
  const manifest = path.join(directory, 'beta-mac.yml')
  fs.writeFileSync(
    manifest,
    `version: 1.2.3\nfiles:\n  - url: ${artifactName}\n    sha512: ${sha512}\n`
  )

  const notes = '## 改进\n\n完整说明："引号"与换行\n\n- 更新进度'
  const result = prepareUpdateManifest(manifest, '1.2.3', 25, notes)

  assert.deepEqual(result, {
    version: '1.2.3',
    artifactName,
    stagingPercentage: 25,
  })
  assert.match(fs.readFileSync(manifest, 'utf8'), /stagingPercentage: 25/)
  const yaml = require('js-yaml')
  const feed = yaml.load(fs.readFileSync(manifest, 'utf8'))
  assert.equal(feed.releaseNotes, notes)
  assert.equal(feed.files[0].sha512, sha512)
  prepareUpdateManifest(manifest, '1.2.3', 100, `${notes}\nSecond pass`)
  assert.equal(yaml.load(fs.readFileSync(manifest, 'utf8')).releaseNotes, `${notes}\nSecond pass`)
})

test('update policy enables background download and quit installation for both channels', () => {
  const { resolveUpdatePolicy } = require('./source-module.cjs')('update-policy')

  assert.deepEqual(resolveUpdatePolicy('beta'), {
    feedChannel: 'beta',
    allowPrerelease: true,
    autoDownload: true,
    autoInstallOnAppQuit: true,
    allowDowngrade: false,
  })
  assert.deepEqual(resolveUpdatePolicy('stable'), {
    feedChannel: 'latest',
    allowPrerelease: false,
    autoDownload: true,
    autoInstallOnAppQuit: true,
    allowDowngrade: false,
  })
})
