import { isLocalAppMode } from '@/shared/api/runtime'
import { CircleCheck, Info, LoaderCircle, OctagonX, TriangleAlert } from 'lucide-react'
import { useTheme } from 'next-themes'
import type { CSSProperties } from 'react'
import { Toaster as Sonner } from 'sonner'

type ToasterProps = React.ComponentProps<typeof Sonner>

const Toaster = ({ ...props }: ToasterProps) => {
  const { theme = 'system' } = useTheme()
  const isDesktop = isLocalAppMode()
  const { style, ...sonnerProps } = props

  return (
    <Sonner
      theme={theme as ToasterProps['theme']}
      className="toaster group"
      duration={3_000}
      icons={{
        success: <CircleCheck className="size-4" />,
        info: <Info className="size-4" />,
        warning: <TriangleAlert className="size-4" />,
        error: <OctagonX className="size-4" />,
        loading: <LoaderCircle className="size-4 animate-spin" />,
      }}
      toastOptions={{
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
