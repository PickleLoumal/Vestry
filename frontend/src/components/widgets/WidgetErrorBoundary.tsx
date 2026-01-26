import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react';
import { Card, CardContent } from '../ui/Card'

interface Props {
  children: ReactNode
  widget: any
}

interface State {
  hasError: boolean
  error: Error | null
}

export class WidgetErrorBoundary extends Component<Props, State> {
  public state: State = {
    hasError: false,
    error: null
  }

  public static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error }
  }

  public componentDidCatch(error: Error, errorInfo: ErrorInfo) {
    console.error('Widget render error:', error, errorInfo)
  }

  public render() {
    if (this.state.hasError) {
      return (
        <Card className="bg-red-50 border-red-100">
          <CardContent className="flex items-center gap-3 py-4">
            <AlertTriangle className="text-red-500 w-5 h-5" />
            <div>
              <p className="font-mono text-xs font-medium text-red-900">Widget Error</p>
              <p className="text-[10px] font-mono text-red-700/60">
                {this.props.widget?.widget}: {this.state.error?.message}
              </p>
            </div>
          </CardContent>
        </Card>
      )
    }

    return this.props.children
  }
}

