import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { InvitationPage } from './InvitationPage'
import './invitation.css'

const root = document.getElementById('root')
if (!root) throw new Error('Invitation root element not found')

createRoot(root).render(
  <StrictMode>
    <InvitationPage />
  </StrictMode>
)
