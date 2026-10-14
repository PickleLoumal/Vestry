import { isLocalAppMode } from '@/shared/api/runtime'
import { useTheme } from 'next-themes'
import type { CSSProperties } from 'react'
import { Toaster as Sonner } from 'sonner'
import { toastStatusIcons } from './toast-icons'
import './sonner.css'
import './feedback-actions.css'

type ToasterProps = React.ComponentProps<typeof Sonner>

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = 'system' } = useTheme()
  const isDesktop = isLocalAppMode()
  const { style, ...sonnerProps } = props

  return (
    <Sonner
      theme={theme as ToasterProps['theme']}
      className="toaster group electron-no-drag vestry-feedback-actions"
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
  )
}

export { Toaster }
