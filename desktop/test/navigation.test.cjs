const assert = require('node:assert/strict')
const test = require('node:test')

const {
  getDesktopNavigationState,
  goBackWithinApp,
  goForwardWithinApp,
} = require('../dist/navigation.js')

function createHistory({ activeIndex, urls }) {
  const calls = []

  return {
    calls,
    history: {
      canGoToOffset(offset) {
        const targetIndex = activeIndex + offset
        return targetIndex >= 0 && targetIndex < urls.length
      },
      getActiveIndex() {
        return activeIndex
      },
      getEntryAtIndex(index) {
        const url = urls[index]
        return url ? { url } : null
      },
      goBack() {
        calls.push('back')
      },
      goForward() {
        calls.push('forward')
      },
    },
  }
}

const isAppUrl = (url) => url.startsWith('http://127.0.0.1:49152/')

test('navigation state only enables adjacent entries that belong to the app', () => {
  const { history } = createHistory({
    activeIndex: 1,
    urls: [
      'data:text/html,<p>Starting Vestry</p>',
      'http://127.0.0.1:49152/overview',
      'http://127.0.0.1:49152/accounts',
    ],
  })

  assert.deepEqual(getDesktopNavigationState(history, isAppUrl), {
    canGoBack: false,
    canGoForward: true,
  })
})

test('back and forward refuse to cross the trusted renderer boundary', () => {
  const blockedBack = createHistory({
    activeIndex: 1,
    urls: [
      'data:text/html,<p>Starting Vestry</p>',
      'http://127.0.0.1:49152/overview',
    ],
  })
  const allowedForward = createHistory({
    activeIndex: 0,
    urls: [
      'http://127.0.0.1:49152/overview',
      'http://127.0.0.1:49152/accounts',
    ],
  })

  assert.equal(goBackWithinApp(blockedBack.history, isAppUrl), false)
  assert.deepEqual(blockedBack.calls, [])

  assert.equal(goForwardWithinApp(allowedForward.history, isAppUrl), true)
  assert.deepEqual(allowedForward.calls, ['forward'])
})
