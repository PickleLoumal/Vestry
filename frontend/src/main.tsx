import { ThemeProvider } from 'next-themes'
import { type ComponentType, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter/index.css'
import '@fontsource/instrument-serif/400.css'
import './index.css'

async function loadApp(): Promise<ComponentType> {
  if (import.meta.env.VITE_VESTRY_DEPLOY_TARGET === 'public_site') {
    return (await import('./PublicApp')).default
  }
  return (await import('./App')).default
}

async function bootstrap() {
  const App = await loadApp()
  const root = document.getElementById('root')

  if (!root) {
    throw new Error('Vestry root element not found')
  }

  createRoot(root).render(
    <StrictMode>
      <ThemeProvider attribute="class" defaultTheme="light" enableSystem>
        <App />
      </ThemeProvider>
    </StrictMode>
  )
}

void bootstrap()
