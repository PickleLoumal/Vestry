import { Button } from '@/components/ui/Button'
import * as Dialog from '@radix-ui/react-dialog'
import { useState } from 'react'
import wordmarkUrl from './assets/leviathanvestry-display.svg'
import brandBackgroundUrl from './assets/leviathanvestry-saas-abstract-muted-v4.png'
import workspacePreviewUrl from './assets/vestry-workspace.png'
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
  const [view, setView] = useState<'intro' | 'workspace' | 'privacy'>('intro')
  const isPrivacy = view === 'privacy'
  const actionClassName = `siri-welcome__action ${buttonStyle === 'transparent' ? 'vestry-fluid-label relative' : ''}`

  return (
    <div className="siri-welcome__content" data-view={view}>
      <div className="siri-welcome__art" aria-hidden="true">
        <div className="siri-welcome__scene siri-welcome__scene--brand">
          <img className="siri-welcome__brand-background" src={brandBackgroundUrl} alt="" />
          <span
            className="siri-welcome__brand-wordmark"
            style={{ maskImage: `url("${wordmarkUrl}")` }}
          />
        </div>
        <div className="siri-welcome__scene siri-welcome__scene--workspace">
          <img className="siri-welcome__workspace" src={workspacePreviewUrl} alt="" />
        </div>
      </div>

      <div className="siri-welcome__body">
        <div className="siri-welcome__heading">
          <Dialog.Title className="vestry-type-display">Leviathanvestry</Dialog.Title>
          <span className="siri-welcome__badge vestry-type-xs">Beta</span>
        </div>
        <Dialog.Description className="siri-welcome__subtitle vestry-type-normal">
          {isPrivacy
            ? 'Your money is personal. Your data stays in your control.'
            : 'All your finances, thoughtfully connected.'}
        </Dialog.Description>
        <div className="siri-welcome__details" aria-hidden={isPrivacy} inert={isPrivacy}>
          <div className="siri-welcome__details-inner">
            <p className="siri-welcome__description vestry-type-normal">
              Bring your accounts, transactions, and goals into one clear picture. Make everyday
              decisions with a longer view.
            </p>
            <p className="siri-welcome__note vestry-type-small">
              Your email address and account information are used to verify invited access and keep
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
              Your financial data is stored on your Mac by default. When you use AI or other
              connected features, only the context needed for your request is sent to the relevant
              service providers. Product analytics and crash diagnostics are off by default; you can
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
            actionMotion
            tone="dark"
            variant={buttonStyle === 'transparent' ? 'ghost' : 'default'}
            data-welcome-button={buttonStyle}
            className={actionClassName}
            onClick={() => setView('workspace')}
          >
            Cancel
          </Button>
        )}
        <Button
          actionMotion
          tone="dark"
          variant={buttonStyle === 'transparent' ? 'ghost' : 'default'}
          data-welcome-button={buttonStyle}
          className={actionClassName}
          onClick={() => {
            if (view === 'intro') {
              setView('workspace')
              return
            }
            if (view === 'workspace') {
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
        <Dialog.Content className="siri-welcome vestry-type-normal electron-no-drag">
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
