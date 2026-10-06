import { StrictMode, useSyncExternalStore } from 'react'
import { createRoot } from 'react-dom/client'
import { InvitationPage } from './InvitationPage'
import './invitation.css'

const mobileViewport = window.matchMedia('(max-width: 1023px)')
const subscribeViewport = (onChange: () => void) => {
  mobileViewport.addEventListener('change', onChange)
  return () => mobileViewport.removeEventListener('change', onChange)
}
const isMobileViewport = () => mobileViewport.matches

function InvitationApp() {
  const mobile = useSyncExternalStore(subscribeViewport, isMobileViewport)
  if (!mobile) return <InvitationPage />
  return (
    <main className="invitation-desktop-required">
      <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <rect x="3" y="3" width="18" height="13" rx="2" />
        <path d="M12 16v5M8 21h8" />
      </svg>
      <p>Please open this page on a desktop or laptop.</p>
    </main>
  )
}

const root = document.getElementById('root')
if (!root) throw new Error('Invitation root element not found')

createRoot(root).render(
  <StrictMode>
    <InvitationApp />
  </StrictMode>
)
