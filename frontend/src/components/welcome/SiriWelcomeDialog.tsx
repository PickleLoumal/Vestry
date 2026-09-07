import { Button } from '@/components/ui/Button'
import { Cancel01Icon, Knowledge02Icon, MoneyReceiveFlow01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import * as Dialog from '@radix-ui/react-dialog'
import { WebGLHero } from './LeviathanHero'
import { LiquidGlassSurface } from './LiquidGlassSurface'
import './siri-welcome.css'

export interface SiriWelcomeDialogProps {
  backdrop?: 'preview' | 'app'
  buttonStyle?: 'current' | 'transparent'
  open: boolean
  onOpenChange: (open: boolean) => void
  onGetStarted?: () => void
}

/** Shared by Storybook and the temporary app welcome presentation. */
export function SiriWelcomeDialog({
  open,
  onOpenChange,
  onGetStarted,
  buttonStyle = 'current',
  backdrop = 'preview',
}: SiriWelcomeDialogProps) {
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="siri-welcome-overlay" data-backdrop={backdrop} />
        <Dialog.Content className="siri-welcome electron-no-drag" aria-describedby={undefined}>
          <LiquidGlassSurface />
          <div className="siri-welcome__art">
            <WebGLHero fill blue label="Leviathanvestry 1 animated WebGL wordmark" />
          </div>
          <div className="siri-welcome__content">
            <div className="siri-welcome__hero-space" aria-hidden="true" />
            <Dialog.Close className="siri-welcome__close" aria-label="Close welcome">
              <HugeiconsIcon icon={Cancel01Icon} size={18} aria-hidden />
            </Dialog.Close>
            <div className="siri-welcome__body">
              <Dialog.Title className="sr-only">Welcome to Vestry</Dialog.Title>
              <div className="siri-welcome__benefits">
                <div className="siri-welcome__benefit">
                  <HugeiconsIcon
                    icon={MoneyReceiveFlow01Icon}
                    size={22}
                    strokeWidth={1.5}
                    aria-hidden
                  />
                  <div>
                    <h3>All your finances in one place</h3>
                    <p>
                      From everyday money management to long-term planning, in one clear and
                      connected workspace.
                    </p>
                  </div>
                </div>
                <div className="siri-welcome__benefit">
                  <HugeiconsIcon icon={Knowledge02Icon} size={22} strokeWidth={1.5} aria-hidden />
                  <div>
                    <h3>Institutional wealth expertise</h3>
                    <p>
                      Proven financial frameworks bring institutional discipline to everyday wealth
                      decisions.
                    </p>
                  </div>
                </div>
              </div>
              <Button
                actionMotion
                tone="dark"
                variant={buttonStyle === 'transparent' ? 'ghost' : 'default'}
                data-welcome-button={buttonStyle}
                className={`siri-welcome__action ${buttonStyle === 'transparent' ? 'vestry-fluid-label relative text-white hover:text-white' : ''}`}
                onClick={() => {
                  onGetStarted?.()
                  onOpenChange(false)
                }}
              >
                Get started
              </Button>
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}
