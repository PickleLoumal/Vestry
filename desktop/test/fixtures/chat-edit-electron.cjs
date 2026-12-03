// Driven by tests/test_chat_electron_e2e.py with an isolated desktop home.
const assert = require('node:assert/strict')
const { setTimeout: delay } = require('node:timers/promises')
const { _electron: electron } = require('playwright-core')

const [port, user, source, original, edited, side] = process.argv.slice(2)
const origin = 'http://127.0.0.1:' + port

async function until(predicate, description) {
  const deadline = Date.now() + 60000
  while (Date.now() < deadline) {
    if (predicate()) return
    await delay(50)
  }
  throw new Error('Timed out waiting for ' + description)
}

async function run() {
  const { VESTRY_E2E_SESSION: sessionCookie, ...env } = process.env
  const app = await electron.launch({ executablePath: require('electron'), args: ['.'], env, timeout: 30000 })
  const outgoing = []
  const incoming = []
  const httpErrors = []
  try {
    await app.context().addCookies([{ name: 'vestry_session', value: sessionCookie, url: origin, httpOnly: true, sameSite: 'Strict' }])
    const win = await app.firstWindow()
    win.setDefaultTimeout(30000)
    win.on('response', response => {
      const url = new URL(response.url())
      if (url.origin === origin && response.status() >= 400) httpErrors.push([url.pathname, response.status()])
    })
    // Cold desktop startup must also work when the optional font service is offline.
    await app.context().route('https://fonts.googleapis.com/**', route => route.abort('internetdisconnected'))
    win.on('websocket', socket => {
      if (new URL(socket.url()).pathname !== '/agents/ws') return
      socket.on('framesent', ({ payload }) => outgoing.push(JSON.parse(payload)))
      socket.on('framereceived', ({ payload }) => incoming.push(JSON.parse(payload)))
    })
    await app.context().addInitScript(user => {
      localStorage.setItem('vestry_first_entry_welcome_v1:' + user, '1')
      localStorage.setItem('vestry_model', 'deepseek-flash-effort-high')
    }, user)
    await win.waitForURL(origin + '/**')
    await win.goto(origin + '/chat?session=' + source)
    const version = await app.evaluate(() => process.versions.electron)
    assert.equal(version, require('electron/package.json').version)
    assert.equal(await win.evaluate(async () => {
      await window.vestryDesktop.waitForBackendReady()
      return (await window.vestryDesktop.getBackendStatus()).state
    }), 'ready')
    const privacy = win.getByRole('dialog', { name: 'Privacy and diagnostics' })
    await privacy.getByRole('switch', { name: 'Share product analytics' }).click()
    await privacy.getByRole('switch', { name: 'Send crash reports' }).click()
    await privacy.getByRole('button', { name: 'Continue' }).click()
    const requests = method => outgoing.filter(frame => frame.method === method)
    const completed = (thread, token) => {
      const request = requests('turn/start').find(frame => frame.params.threadId === thread &&
        frame.params.input.some(item => item.text?.includes(token)))
      const turn = request && incoming.find(frame => frame.id === request.id)?.result?.turn?.id
      return turn && incoming.some(frame => frame.method === 'turn/completed' &&
        frame.params.threadId === thread && frame.params.turn.id === turn && frame.params.turn.status === 'completed')
    }
    const composer = win.locator('[contenteditable="true"]').last()
    const send = async (token, buttonName) => {
      await composer.fill('Reply with this exact word: ' + token)
      await win.getByRole('button', { name: buttonName, exact: true }).click()
    }
    await send(original, 'Send message')
    await until(() => completed(source, original), 'original response')
    await win.locator('[data-user-message-bubble]').filter({ hasText: original }).hover()
    await win.getByRole('button', { name: 'Edit message', exact: true }).first().click()
    await win.waitForFunction(token => document.querySelector('[contenteditable="true"]')?.textContent.includes(token), original)
    await send(edited, 'Send message')
    await until(() => requests('turn/start').length === 2, 'edited turn admission')
    assert.deepEqual(outgoing.filter(frame => ['turn/start', 'thread/revert', 'thread/fork'].includes(frame.method))
      .map(frame => [frame.method, frame.params.threadId]), [
      ['turn/start', source], ['thread/revert', source], ['turn/start', source],
    ])
    assert.equal(requests('vestry/subscribe').filter(frame => frame.params.sessionId === source).length, 1)
    await composer.fill('Reply with this exact word: ' + side)
    await composer.press('Tab')
    await win.getByRole('button', { name: /More options for/ }).click()
    await win.getByText('Open in side chat', { exact: true }).click()
    await until(() => requests('thread/fork').length === 1, 'side chat fork')
    const forkRequest = requests('thread/fork')[0]
    assert.equal(forkRequest.params.threadId, source)
    await until(() => incoming.some(frame => frame.id === forkRequest.id && frame.result?.thread?.id), 'fork response')
    const child = incoming.find(frame => frame.id === forkRequest.id).result.thread.id
    assert.notEqual(child, source)
    await until(() => completed(child, side) && completed(source, edited), 'both real responses')
    assert.equal(requests('turn/start').length, 3)
    assert.equal(requests('thread/fork').length, 1)
    assert.equal(requests('thread/revert').length, 1)
    await win.waitForURL(url => url.searchParams.get('session') === child)
    const transcript = win.locator('[data-chat-scroll-container]')
    await transcript.locator('[data-user-message-bubble]').filter({ hasText: side }).waitFor()
    await transcript.locator('[data-chat-message-role="strategist"]').filter({ hasText: side }).waitFor()
    await win.goto(origin + '/chat?session=' + source)
    await transcript.locator('[data-user-message-bubble]').filter({ hasText: edited }).waitFor()
    await transcript.locator('[data-chat-message-role="strategist"]').filter({ hasText: edited }).waitFor()
    const text = await transcript.innerText()
    assert.ok(!text.includes(original) && !text.includes(side))
    assert.deepEqual(httpErrors.filter(([path]) => path.startsWith('/agents/')), [])
    console.log('Electron %s: same-thread edit, one subscription before fork, both threads completed, source reload verified.', version)
  } catch (error) {
    console.error('Outgoing methods:', outgoing.map(frame => frame.method))
    console.error('Incoming RPC errors:', incoming.flatMap(frame => frame.error ? [frame.error.code] : []))
    console.error('Local HTTP errors:', httpErrors)
    const win = app.windows()[0]
    if (win) console.error('Desktop window:', win.url(), (await win.locator('body').innerText({ timeout: 1000 }).catch(() => '')).slice(-1200))
    throw error
  } finally {
    await app.close()
  }
}

run().catch(error => { console.error(error); process.exitCode = 1 })
