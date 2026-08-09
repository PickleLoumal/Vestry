import '@fontsource-variable/inter/index.css'
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { ChangelogPage } from './pages/ChangelogPage'

const root = document.getElementById('root')

if (!root) {
  throw new Error('Changelog preview root not found')
}

createRoot(root).render(
  <StrictMode>
    <ChangelogPage />
  </StrictMode>
)
