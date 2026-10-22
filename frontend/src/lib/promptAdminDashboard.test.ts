import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
const root = resolve(process.cwd(), '../services/prompt-distributor/public/admin')
const html = readFileSync(join(root, 'index.html'), 'utf8')
const script = readFileSync(join(root, 'app.js'), 'utf8')
const prompt = {
  prompt_id: 'insights/daily-v1',
  version: 1,
  text: 'current prompt',
}
const base = {
  now: Date.now(),
  revision: 'release-one',
  release: { prompts: [prompt] },
  source: {},
  directory: {},
  summary: {
    users: 2,
    devices: 1,
    current: 0,
    pending: 1,
    failed: 0,
    unreported: 1,
  },
  total: 2,
  limit: 50,
  rows: [
    {
      user_id: 'user-a',
      email: '<img src=x onerror=alert(1)>',
      device_id: 'device',
      device_name: 'Mac',
      sync_state: 'pending',
      online: false,
      installed: [prompt],
      used: [{ ...prompt, version: 0 }],
      last_seen: 1,
    },
    { user_id: 'user-b', email: 'b@example.invalid', sync_state: 'unreported' },
  ],
}
const fetcher = vi.fn()
beforeEach(() => {
  vi.useFakeTimers()
  document.documentElement.innerHTML = html
  vi.stubGlobal('fetch', fetcher)
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value: function () {
      this.open = true
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value: function () {
      this.open = false
    },
  })
  fetcher.mockImplementation(
    async (url: string) =>
      new Response(
        JSON.stringify(
          url.endsWith('/audit')
            ? []
            : url.includes('versions?')
              ? { versions: [1, 2] }
              : url.includes('version?')
                ? {
                    name: 'daily-v1',
                    version: Number(new URL(url, 'https://test').searchParams.get('version')),
                    prompt: 'selected',
                    labels: [],
                  }
                : base
        )
      )
  )
})
afterEach(() => {
  vi.clearAllTimers()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.resetAllMocks()
})
const flush = () => vi.advanceTimersByTimeAsync(0)
it('shows received and used separately, preserves unknown state and escapes account names', async () => {
  // biome-ignore lint/security/noGlobalEval: execute only the checked-in dashboard in a jsdom test.
  window.eval(script)
  await flush()
  expect(document.querySelectorAll('#devices tr')).toHaveLength(2)
  expect(document.querySelector('#devices img')).toBeNull()
  expect(document.getElementById('devices')?.textContent).toContain('<img src=x onerror=alert(1)>')
  expect(document.getElementById('devices')?.textContent).toContain('内置')
  expect(document.getElementById('devices')?.textContent).toContain('版本未知')
  expect(document.getElementById('devices')?.textContent).toContain('待更新')
})
it('filters pending devices and publishes only a selected version against the viewed revision', async () => {
  // biome-ignore lint/security/noGlobalEval: execute only the checked-in dashboard in a jsdom test.
  window.eval(script)
  await flush()
  const filter = document.getElementById('filter') as HTMLSelectElement
  filter.value = 'pending'
  filter.dispatchEvent(new Event('change'))
  await flush()
  expect(fetcher.mock.calls.at(-1)?.[0]).toContain('state=pending')
  ;(document.querySelector('#releases button') as HTMLButtonElement).click()
  await flush()
  expect((document.getElementById('publish') as HTMLButtonElement).disabled).toBe(true)
  const select = document.getElementById('version-select') as HTMLSelectElement
  select.value = '2'
  select.dispatchEvent(new Event('change'))
  await flush()
  expect((document.getElementById('publish') as HTMLButtonElement).disabled).toBe(false)
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  ;(document.getElementById('publish') as HTMLButtonElement).click()
  await flush()
  const call = fetcher.mock.calls.find((c) => c[0] === '/admin/api/publish')
  expect(JSON.parse(call?.[1].body)).toEqual({
    name: 'daily-v1',
    version: 2,
    expected_revision: 'release-one',
  })
})
