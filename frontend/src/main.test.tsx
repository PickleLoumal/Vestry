import { afterEach, expect, it, vi } from 'vitest'

const telemetry = vi.hoisted(() => ({
  initializeTelemetry: vi.fn(),
  captureTelemetryError: vi.fn(),
  captureTelemetryEvent: vi.fn(),
}))
const render = vi.hoisted(() => vi.fn())
vi.mock('./lib/telemetry', () => telemetry)
vi.mock('./App', () => ({ default: () => null }))
vi.mock('./routePages', () => ({ preloadMenuPage: vi.fn() }))
vi.mock('react-dom/client', () => ({ createRoot: () => ({ render }) }))
vi.mock('./components/errors/RootErrorBoundary', () => ({
  RootErrorBoundary: () => null, RootFatalErrorScreen: () => null,
}))

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.replaceChildren()
})

it.each([
  { state: 'ready', owned: false },
  { state: 'failed', owned: true },
  { state: 'failed', owned: false },
])('keeps fatal UI visible for a $state backend with reporting ownership $owned', async ({ state, owned }) => {
  vi.resetModules()
  let completeConsent!: () => void
  telemetry.initializeTelemetry.mockImplementation(() => new Promise<void>(resolve => { completeConsent = resolve }))
  const failure = new Error('Startup readiness failed')
  const getBackendStatus = vi.fn(async () => ({ state, failureReportingOwned: owned }))
  vi.stubGlobal('vestryDesktop', {
    waitForBackendReady: vi.fn(async () => { throw failure }),
    getBackendStatus,
  })
  vi.spyOn(console, 'error').mockImplementation(() => {})
  document.body.innerHTML = '<div id="root"></div>'
  await import('./main')
  await vi.waitFor(() => expect(render.mock.calls[0]?.[0].props.error).toBe(failure))
  await vi.waitFor(() => expect(telemetry.initializeTelemetry).toHaveBeenCalledTimes(1))
  await vi.dynamicImportSettled()
  expect(telemetry.captureTelemetryError).not.toHaveBeenCalled()
  completeConsent()
  await vi.waitFor(() => expect(getBackendStatus).toHaveBeenCalledTimes(1))
  expect(telemetry.captureTelemetryError).toHaveBeenCalledTimes(owned ? 0 : 1)
  if (!owned) {
    expect(telemetry.captureTelemetryError).toHaveBeenCalledWith(failure, 'renderer_bootstrap_failed', expect.anything())
  }
})
