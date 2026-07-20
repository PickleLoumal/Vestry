import { VestryLogo } from '@/components/brand/VestryLogo'
import { Button } from '@/components/ui/button'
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
      className="relative grid min-h-dvh place-items-center overflow-hidden bg-background px-6 py-12 text-foreground"
      data-testid="root-fatal-error"
    >
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 opacity-60 [background:radial-gradient(circle_at_50%_38%,color-mix(in_oklab,var(--foreground)_5%,transparent),transparent_42%)]"
      />
      <section className="relative flex w-full max-w-md flex-col items-center text-center">
        <VestryLogo className="mb-8 size-12" shape="rounded" variant="gray" />
        <p className="mb-3 text-[0.68rem] font-semibold tracking-[0.22em] text-muted-foreground uppercase">
          Vestry
        </p>
        <h1 className="font-serif text-[2rem] leading-tight tracking-[-0.025em]">
          Something interrupted this view.
        </h1>
        <p className="mt-4 max-w-sm text-sm leading-6 text-muted-foreground">
          Your data is safe. Reload Vestry to restore the application. If this keeps happening, the
          error has been recorded for diagnosis.
        </p>
        <Button className="mt-8 min-w-28" size="lg" type="button" onClick={reload}>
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
