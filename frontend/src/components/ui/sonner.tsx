import { isLocalAppMode } from '@/shared/api/runtime'
import { useTheme } from 'next-themes'
import type { CSSProperties, PointerEvent } from 'react'
import { createPortal } from 'react-dom'
import { Toaster as Sonner } from 'sonner'
import { toastStatusIcons } from './toast-icons'
import './sonner.css'
import './feedback-actions.css'

type ToasterProps = React.ComponentProps<typeof Sonner>

function isolateActionPointer(event: PointerEvent<HTMLDivElement>) {
  // Sonner captures the hit node before checking whether it is a button.
  // Nested labels must remain action clicks rather than starting a swipe.
  if (event.target instanceof Element && event.target.closest('button, a[href], [role="button"]')) {
    event.stopPropagation()
  }
}

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = 'system' } = useTheme()
  const isDesktop = isLocalAppMode()
  const { style, ...sonnerProps } = props

  return createPortal(
    // Keep native no-drag hit regions after the application's draggable chrome.
    <div
      className="electron-no-drag"
      data-vestry-toast-layer
      onPointerDownCapture={isolateActionPointer}
    >
      <Sonner
        theme={theme as ToasterProps['theme']}
        className="toaster group vestry-feedback-actions"
        duration={3_000}
        icons={toastStatusIcons}
        toastOptions={{
          style: { padding: '8px 16px' },
        }}
        {...sonnerProps}
        style={
          {
            '--border-radius': '16px',
            // Sonner's unlayered theme CSS wins over Tailwind utility layers.
            // Feed its native variables so every toast follows the app palette.
            '--normal-bg': 'var(--popover)',
            '--normal-text': 'var(--popover-foreground)',
            '--normal-border': 'var(--border)',
            '--normal-bg-hover': 'var(--control-hover)',
            '--normal-border-hover': 'var(--border)',
            ...style,
          } as CSSProperties
        }
        position="top-center"
        offset={{ top: isDesktop ? '52px' : '20px' }}
        mobileOffset={{ top: isDesktop ? '52px' : '16px' }}
      />
    </div>,
    document.body
  )
}

export { Toaster }
