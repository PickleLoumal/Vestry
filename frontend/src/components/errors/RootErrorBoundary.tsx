import { toastIcons } from '@/components/ui/toast-icons'
import { Button } from '@/components/ui/Button'
import { Toaster } from '@/components/ui/sonner'
import { copyTextToClipboard } from '@/pages/ChatPage/clipboard'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Component, type ErrorInfo, type ReactNode, useEffect } from 'react'
import { toast } from 'sonner'

type RootErrorBoundaryProps = {
  children: ReactNode
  onError?: (error: unknown, errorInfo: ErrorInfo) => void
}

type RootErrorBoundaryState = {
  failed: boolean
  error: unknown
  componentStack?: string | null
}

function errorMessage(error: unknown): string {
  if (error instanceof Error) return `${error.name}: ${error.message}`
  if (typeof error === 'string') return error
  if (error == null) return 'No error details were provided.'
  try {
    return JSON.stringify(error) ?? String(error)
  } catch {
    return String(error)
  }
}

function errorTrace(error: unknown): string {
  const seen = new Set<unknown>()
  const traces: string[] = []
  let current = error
  while (!seen.has(current)) {
    seen.add(current)
    traces.push(
      current instanceof Error ? current.stack || errorMessage(current) : errorMessage(current)
    )
    if (!(current instanceof Error) || current.cause === undefined) break
    current = current.cause
  }
  return traces.join('\n\nCaused by:\n')
}

export function RootFatalErrorScreen({
  error,
  componentStack,
  stage = 'render',
  onReload,
}: {
  error?: unknown
  componentStack?: string | null
  stage?: 'startup' | 'render'
  onReload?: () => void
}) {
  useEffect(() => {
    void window.vestryDesktop?.reportBootstrap?.(false).catch(console.warn)
  }, [])
  const reload = onReload ?? (() => window.location.reload())
  const phase = stage === 'startup' ? 'Application startup' : 'Rendering this view'
  const component = componentStack?.trim().split('\n')[0]?.trim()
  const location =
    error instanceof Error
      ? error.stack
          ?.split('\n')
          .slice(1)
          .find((line) => line.trim())
          ?.trim()
      : undefined
  const trace = errorTrace(error)
  const diagnostics = [
    `Vestry — ${phase}`,
    `Page: ${window.location.pathname}`,
    trace,
    componentStack?.trim() ? `Component stack:\n${componentStack.trim()}` : null,
  ]
    .filter(Boolean)
    .join('\n\n')

  const copyDetails = async () => {
    try {
      await copyTextToClipboard(diagnostics)
      toast.success('Copied', { icon: toastIcons.copy })
    } catch {
      toast.error('Could not copy details. Try again.')
    }
  }

  return (
    <main
      className="electron-no-drag relative grid min-h-dvh place-items-center overflow-hidden bg-surface-soft px-6 py-12 font-sans text-foreground antialiased"
      // Recovery must remain interactive even if the failed tree left a modal's body lock behind.
      style={{ pointerEvents: 'auto' }}
      data-testid="root-fatal-error"
    >
      <section className="relative flex w-full min-w-0 max-w-2xl flex-col items-center text-center">
        <HugeiconsIcon icon={Alert02Icon} size={32} strokeWidth={1.5} className="text-subtle" />
        <h1 className="mt-3 text-[20px] font-medium tracking-[-0.02em] text-foreground text-balance">
          Something interrupted this view.
        </h1>
        <p className="mt-3 text-[13px] leading-5 tracking-tight text-muted-foreground">
          {phase} failed. Review the details below, then reload Vestry to try again.
        </p>
        <div className="mt-5 w-full min-w-0 rounded-xl border border-border bg-background p-4 text-left text-[13px]">
          <p className="whitespace-pre-wrap break-words font-mono text-foreground" role="alert">
            {errorMessage(error)}
          </p>
          <dl className="mt-4 space-y-2 break-words text-secondary-text">
            <div>
              <dt className="font-medium text-foreground">Page</dt>
              <dd>{window.location.pathname}</dd>
            </div>
            {component ? (
              <div>
                <dt className="font-medium text-foreground">Component</dt>
                <dd className="font-mono">{component}</dd>
              </div>
            ) : null}
            {location ? (
              <div>
                <dt className="font-medium text-foreground">Reported location</dt>
                <dd className="font-mono">{location}</dd>
              </div>
            ) : null}
          </dl>
          <details className="mt-4">
            <summary className="cursor-pointer font-medium text-foreground">
              Diagnostic details
            </summary>
            <pre className="mt-3 max-h-72 overflow-auto whitespace-pre-wrap break-words text-xs leading-5 text-secondary-text">
              {diagnostics}
            </pre>
          </details>
        </div>
        <div className="mt-6 flex flex-wrap justify-center gap-2">
          <Button
            className="h-8 min-w-28 rounded-full px-4 text-[13px] tracking-tight"
            type="button"
            onClick={reload}
          >
            Reload Vestry
          </Button>
          <Button
            variant="outline"
            className="h-8 rounded-full px-4 text-[13px]"
            type="button"
            onClick={() => void copyDetails()}
          >
            Copy details
          </Button>
        </div>
      </section>
      <Toaster />
    </main>
  )
}

export class RootErrorBoundary extends Component<RootErrorBoundaryProps, RootErrorBoundaryState> {
  state: RootErrorBoundaryState = { failed: false, error: null }

  static getDerivedStateFromError(error: unknown): RootErrorBoundaryState {
    return { failed: true, error }
  }

  componentDidCatch(error: unknown, errorInfo: ErrorInfo) {
    this.setState({ componentStack: errorInfo.componentStack })
    this.props.onError?.(error, errorInfo)
  }

  render() {
    if (this.state.failed) {
      return (
        <RootFatalErrorScreen error={this.state.error} componentStack={this.state.componentStack} />
      )
    }

    return this.props.children
  }
}
