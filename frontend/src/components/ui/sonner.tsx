import { isLocalAppMode } from '@/shared/api/runtime'
import { toastStatusIcons } from './toast-icons'
import { useTheme } from 'next-themes'
import type { CSSProperties } from 'react'
import { Toaster as Sonner } from 'sonner'
import './sonner.css'

type ToasterProps = React.ComponentProps<typeof Sonner>

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = 'system' } = useTheme()
  const isDesktop = isLocalAppMode()
  const { style, ...sonnerProps } = props

  return (
    <Sonner
      theme={theme as ToasterProps['theme']}
      className="toaster group electron-no-drag"
      duration={3_000}
      icons={toastStatusIcons}
      toastOptions={{
        style: { padding: '8px 16px' },
        classNames: {
          toast:
            'group toast group-[.toaster]:bg-background group-[.toaster]:text-foreground group-[.toaster]:border-border group-[.toaster]:shadow-lg',
          description: 'group-[.toast]:text-muted-foreground',
        },
      }}
      {...sonnerProps}
      style={{ '--border-radius': '16px', ...style } as CSSProperties}
      position="top-center"
      offset={{ top: isDesktop ? '52px' : '20px' }}
      mobileOffset={{ top: isDesktop ? '52px' : '16px' }}
    />
  )
}

export { Toaster }
