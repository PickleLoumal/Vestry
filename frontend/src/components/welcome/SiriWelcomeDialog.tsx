import { Button } from '@/components/ui/Button'
import * as Dialog from '@radix-ui/react-dialog'
import { useState } from 'react'
import { WebGLHero } from './LeviathanHero'
import './siri-welcome.css'

export interface SiriWelcomeDialogProps {
  backdrop?: 'preview' | 'app'
  buttonStyle?: 'current' | 'transparent'
  open: boolean
  onOpenChange: (open: boolean) => void
  onGetStarted?: () => void
}

// The full policy lives in docs-site/content/docs/privacy/privacy-policy.mdx.
const PRIVACY_POLICY_URL = 'https://vestry-docs.vercel.app/docs/privacy/privacy-policy'
function WelcomePresentation({
  onOpenChange,
  onGetStarted,
  buttonStyle,
}: Pick<SiriWelcomeDialogProps, 'onOpenChange' | 'onGetStarted' | 'buttonStyle'>) {
  const [view, setView] = useState<'intro' | 'privacy'>('intro')
  const isPrivacy = view === 'privacy'
  const actionClassName = `siri-welcome__action focus-visible:border-transparent focus-visible:ring-0 focus-visible:brightness-125 ${buttonStyle === 'transparent' ? 'vestry-fluid-label relative' : ''}`

  return (
    <div className="siri-welcome__content" data-view={view}>
      <div className="siri-welcome__art" aria-hidden="true">
        {!isPrivacy && <WebGLHero fill wordmarkOffset={24} />}
      </div>

      <div className="siri-welcome__body">
        <Dialog.Title className="sr-only">Welcome to Vestry</Dialog.Title>
        <Dialog.Description className="siri-welcome__subtitle vestry-type-normal">
          {isPrivacy
            ? 'Your money is personal. Your data stays in your control.'
            : 'Bridging generative AI with your living financial context.'}
        </Dialog.Description>
        <div className="siri-welcome__details" aria-hidden={isPrivacy} inert={isPrivacy}>
          <div className="siri-welcome__details-inner">
            <p className="siri-welcome__description vestry-type-normal">
              Bring your accounts, income, expenses, budgets, and financial goals into one unified
              view. Understand your financial position, monitor your progress, and make informed
              decisions with a long-term perspective.
            </p>
            <p className="siri-welcome__note vestry-type-small">
              Your account information is used to verify invited access and keep
              your account secure.{' '}
              <a href={PRIVACY_POLICY_URL} target="_blank" rel="noopener noreferrer">
                Privacy Policy
              </a>
            </p>
          </div>
        </div>
        <div className="siri-welcome__disclosure" aria-hidden={!isPrivacy} inert={!isPrivacy}>
          <div className="siri-welcome__disclosure-inner">
            <p className="siri-welcome__privacy-note vestry-type-normal">
              Your ledger is stored on this Mac. When you use AI or other
              connected features, only the context needed for your request is sent to the relevant
              service providers. Product analytics and crash diagnostics are selected by default in the privacy notice; you can
              change these choices in Settings. Vestry does not sell your personal data or use it
              for targeted advertising.{' '}
              <a href={PRIVACY_POLICY_URL} target="_blank" rel="noopener noreferrer">
                About Vestry &amp; Privacy…
              </a>
            </p>
          </div>
        </div>
      </div>

      <div className="siri-welcome__actions">
        {isPrivacy && (
          <Button
            tone="dark"
            variant={buttonStyle === 'transparent' ? 'ghost' : 'default'}
            data-welcome-button={buttonStyle}
            className={actionClassName}
            onClick={() => setView('intro')}
          >
            Cancel
          </Button>
        )}
        <Button
          tone="dark"
          variant={buttonStyle === 'transparent' ? 'ghost' : 'default'}
          data-welcome-button={buttonStyle}
          className={actionClassName}
          onClick={() => {
            if (view === 'intro') {
              setView('privacy')
              return
            }
            onGetStarted?.()
            onOpenChange(false)
          }}
        >
          {isPrivacy ? 'Get Started' : 'Continue'}
        </Button>
      </div>
    </div>
  )
}

/** Shared by Storybook and the app's first-entry welcome. */
export function SiriWelcomeDialog({
  open,
  onOpenChange,
  onGetStarted,
  buttonStyle = 'transparent',
  backdrop = 'preview',
}: SiriWelcomeDialogProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="siri-welcome-overlay" data-backdrop={backdrop} />
        <Dialog.Content
          className="dark siri-welcome vestry-type-normal electron-no-drag"
          onInteractOutside={(event) => event.preventDefault()}
          onEscapeKeyDown={(event) => event.preventDefault()}
        >
          {open && (
            <WelcomePresentation
              onOpenChange={onOpenChange}
              onGetStarted={onGetStarted}
              buttonStyle={buttonStyle}
            />
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
