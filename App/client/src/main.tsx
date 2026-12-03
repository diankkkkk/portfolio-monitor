import React from 'react'
import ReactDOM from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { AppStateProvider } from '@/context/AppStateContext'
import ErrorBoundary from '@/components/shared/ErrorBoundary'
import App from '@/App'
import { loadRuntimeConfig } from '@/lib/databricksLinks'
import { watchSystemTheme } from '@/lib/theme'
import './index.css'

window.addEventListener('error', (event) => {
  console.error('[ironshore-ui] window error', {
    message: event.message,
    source: event.filename,
    line: event.lineno,
    column: event.colno,
    error: event.error,
  })
})

window.addEventListener('unhandledrejection', (event) => {
  console.error('[ironshore-ui] unhandled rejection', event.reason)
})

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: 2,
      refetchOnWindowFocus: false,
    },
  },
})

async function bootstrap() {
watchSystemTheme()
await loadRuntimeConfig()
ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <AppStateProvider>
          <App />
        </AppStateProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  </React.StrictMode>,
)

}
bootstrap().catch((error) => {
  const root = document.getElementById('root')!
  root.textContent = `Portfolio Monitor could not start: ${error instanceof Error ? error.message : String(error)}. Refresh to retry.`
  root.style.padding = '2rem'
  console.error(error)
})
