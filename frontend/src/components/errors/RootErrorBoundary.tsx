import { Button } from '@/components/ui/Button'
import { Alert02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { Component, type ErrorInfo, type ReactNode } from 'react'

type RootErrorBoundaryProps = {
  children: ReactNode
  onError?: (error: Error, errorInfo: ErrorInfo) => void
}

type RootErrorBoundaryState = {
  error: Error | null
}

export function RootFatalErrorScreen({ onReload }: { onReload?: () => void }) {
  const reload = onReload ?? (() => window.location.reload())

  return (
    <main
      className="electron-no-drag relative grid min-h-dvh place-items-center overflow-hidden bg-[#FBFBFC] px-6 py-12 font-sans text-zinc-950 antialiased"
      // Recovery must remain interactive even if the failed tree left a modal's body lock behind.
      style={{ pointerEvents: 'auto' }}
      data-testid="root-fatal-error"
    >
      <section className="relative flex w-full max-w-[320px] flex-col items-center text-center">
        <HugeiconsIcon icon={Alert02Icon} size={32} strokeWidth={1.5} className="text-zinc-400" />
        <h1 className="mt-3 text-[20px] font-medium tracking-[-0.02em] text-zinc-900 text-balance">
          Something interrupted this view.
        </h1>
        <p className="mt-3 text-[13px] leading-5 tracking-tight text-zinc-500">
          Your data is safe. Reload Vestry to restore the application. If this keeps happening, the
          error has been recorded for diagnosis.
        </p>
        <Button
          className="mt-6 h-8 min-w-28 rounded-full px-4 text-[13px] tracking-tight"
          type="button"
          onClick={reload}
        >
          Reload Vestry
        </Button>
      </section>
    </main>
  )
}

export class RootErrorBoundary extends Component<RootErrorBoundaryProps, RootErrorBoundaryState> {
  state: RootErrorBoundaryState = { error: null }

  static getDerivedStateFromError(error: Error): RootErrorBoundaryState {
    return { error }
  }

  componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    this.props.onError?.(error, errorInfo)
  }

  render() {
    if (this.state.error) {
      return <RootFatalErrorScreen />
    }

    return this.props.children
  }
}
