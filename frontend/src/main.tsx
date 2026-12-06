import { reportStartupPhase } from './components/desktop/startupTiming'
import { initializeTypography } from './components/settings/typographyPreferences'
import { ThemeProvider } from 'next-themes'
import { type ComponentType, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RootErrorBoundary, RootFatalErrorScreen } from './components/errors/RootErrorBoundary'
import { DesktopThemeBridge } from './components/desktop/DesktopThemeBridge'
import '@fontsource-variable/inter/index.css'
import '@fontsource/instrument-serif/400.css'
import './index.css'

reportStartupPhase('entry_begin')
const telemetryReady = (async () => {
  const telemetry = import.meta.env.VITE_VESTRY_DEPLOY_TARGET === 'public_site'
    ? null : await import('./lib/telemetry')
  reportStartupPhase('telemetry_loaded')
  await telemetry?.initializeTelemetry()
  reportStartupPhase('telemetry_ready')
  return telemetry
})()
let backendReadinessError: unknown

function reportRendererFailure(error: unknown, errorCode: string, componentStack?: string | null) {
  // Keep the original failure inspectable even when crash reporting is disabled or unavailable.
  console.error(
    `[Vestry:${errorCode}]`,
    error instanceof Error ? (error.stack ?? error.message) : error
  )
  if (import.meta.env.VITE_VESTRY_DEPLOY_TARGET === 'public_site') return

  void telemetryReady
    .then(async (telemetry) => {
      if (!telemetry) return
      // An early module failure can precede the initial consent read. The fatal
      // screen renders immediately while reporting waits for that same read.
      if (errorCode === 'renderer_bootstrap_failed' && error === backendReadinessError) {
        const status = await window.vestryDesktop?.getBackendStatus().catch(() => null)
        if (status?.state === 'failed' && status.failureReportingOwned) return
      }
      // biome-ignore lint/style/useNamingConvention: telemetry event properties are snake_case.
      telemetry.captureTelemetryEvent('app_start_failed', { error_code: errorCode })
      telemetry.captureTelemetryError(error, errorCode, { componentStack })
    })
    .catch(() => {
      // The fatal-error UI must remain available even when telemetry itself cannot load.
    })
}

async function loadApp(): Promise<ComponentType> {
  if (import.meta.env.VITE_VESTRY_RUNTIME_MODE !== 'local_app' && import.meta.env.VITE_VESTRY_DEPLOY_TARGET === 'public_site') {
    return (await import('./PublicApp')).default
  }
  return (await import('./App')).default
}

async function bootstrap() {
  initializeTypography()
  const [telemetry, App] = await Promise.all([
    telemetryReady,
    loadApp().then(App => {
      reportStartupPhase('app_module_ready')
      if (window.vestryDesktop) {
        void import('./routePages').then(({ preloadMenuPage }) =>
          preloadMenuPage(window.location.pathname)
        ).catch(() => {})
      }
      return App
    }),
    window.vestryDesktop?.waitForBackendReady().catch(error => {
      backendReadinessError = error
      throw error
    }),
  ])
  telemetry?.captureTelemetryEvent('app_started')
  const root = document.getElementById('root')

  if (!root) {
    throw new Error('Vestry root element not found')
  }

  createRoot(root).render(
    <StrictMode>
      <RootErrorBoundary
        onError={(error, info) =>
          reportRendererFailure(error, 'renderer_tree_failed', info.componentStack)
        }
      >
        <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
          <DesktopThemeBridge />
          <App />
        </ThemeProvider>
      </RootErrorBoundary>
    </StrictMode>
  )
  telemetry?.captureTelemetryEvent('app_ready')
}

void bootstrap().catch((error) => {
  reportRendererFailure(error, 'renderer_bootstrap_failed')

  const root = document.getElementById('root')
  if (root) {
    createRoot(root).render(<RootFatalErrorScreen error={error} stage="startup" />)
  }
})
