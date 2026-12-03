import React from 'react'
import { AlertTriangle, RotateCcw } from 'lucide-react'

interface Props {
  children: React.ReactNode
}

interface State {
  hasError: boolean
  error: Error | null
}

export default class ErrorBoundary extends React.Component<Props, State> {
  state: State = { hasError: false, error: null }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, error }
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('[ironshore-ui] render crash', error, info.componentStack)
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="flex min-h-screen items-center justify-center bg-surface-0 p-8">
          <div className="glass-card max-w-lg w-full p-8 text-center space-y-4">
            <AlertTriangle className="mx-auto h-10 w-10 text-amber-400" />
            <h2 className="text-lg font-semibold text-white">Something went wrong</h2>
            <p className="text-sm text-slate-400">
              The panel crashed while rendering. This is usually caused by unexpected data from the API.
            </p>
            {this.state.error && (
              <pre className="mt-2 rounded-lg bg-surface-2 p-3 text-left text-xs text-red-300 overflow-auto max-h-40">
                {this.state.error.message}
              </pre>
            )}
            <button
              onClick={() => {
                this.setState({ hasError: false, error: null })
              }}
              className="inline-flex items-center gap-2 rounded-lg bg-accent-400/10 px-4 py-2 text-sm font-medium text-accent-400 hover:bg-accent-400/20 transition-colors"
            >
              <RotateCcw className="h-4 w-4" />
              Try again
            </button>
          </div>
        </div>
      )
    }

    return this.props.children
  }
}
