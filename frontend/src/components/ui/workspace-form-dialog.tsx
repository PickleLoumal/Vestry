import { Button } from '@/components/ui/Button'
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { cn } from '@/lib/utils'
import { Cancel01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import type { ComponentPropsWithoutRef, FormEventHandler, ReactNode } from 'react'

/** Soft focus overlay shared with the transaction composer. */
export const WORKSPACE_FORM_OVERLAY_CLASS = 'bg-zinc-950/30 backdrop-blur-[1px]'

/** Quiet control chrome for workspace create/edit dialogs. */
export const workspaceFormControlClassName =
  'h-9 rounded-lg border-zinc-200 bg-white text-[13px] shadow-none focus-visible:border-zinc-400 focus-visible:ring-2 focus-visible:ring-zinc-200'

export const workspaceFormLabelClassName = 'text-[13px] font-normal text-zinc-800'

export const workspaceFormHelperClassName = 'text-[12px] leading-4 text-zinc-400'

type WorkspaceFormDialogProps = {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: ReactNode
  description?: ReactNode
  children: ReactNode
  footer: ReactNode
  /** Tailwind max-width class. Default matches savings-goal / account density. */
  maxWidthClassName?: string
  onSubmit?: FormEventHandler<HTMLFormElement>
  formClassName?: string
  /** When true, Escape and outside click do not dismiss. */
  dismissDisabled?: boolean
  contentProps?: Omit<
    ComponentPropsWithoutRef<typeof DialogContent>,
    'className' | 'children' | 'showClose' | 'overlayClassName' | 'motion'
  >
}

/**
 * Shared shell for multi-field workspace dialogs (accounts, subscriptions,
 * installments, goals). Soft overlay + bordered header/footer + scrollable body.
 * Not the transaction composer (amount-first / pills) — labeled field forms only.
 */
export function WorkspaceFormDialog({
  open,
  onOpenChange,
  title,
  description,
  children,
  footer,
  maxWidthClassName = 'max-w-[640px]',
  onSubmit,
  formClassName,
  dismissDisabled = false,
  contentProps,
}: WorkspaceFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showClose={false}
        motion="none"
        overlayClassName={WORKSPACE_FORM_OVERLAY_CLASS}
        className={cn(
          'flex max-h-[calc(100vh-2rem)] w-[calc(100%-2rem)] flex-col gap-0 overflow-hidden p-0',
          maxWidthClassName
        )}
        {...contentProps}
        onEscapeKeyDown={(event) => {
          if (dismissDisabled) event.preventDefault()
          contentProps?.onEscapeKeyDown?.(event)
        }}
        onPointerDownOutside={(event) => {
          if (dismissDisabled) event.preventDefault()
          contentProps?.onPointerDownOutside?.(event)
        }}
      >
        <form onSubmit={onSubmit} className={cn('flex min-h-0 flex-1 flex-col', formClassName)}>
          <DialogHeader className="shrink-0 space-y-1.5 border-b border-zinc-100 px-5 py-4 pr-14 text-left sm:px-6">
            <DialogTitle className="text-base font-medium leading-none tracking-normal text-zinc-950">
              {title}
            </DialogTitle>
            {description ? (
              <DialogDescription className="text-[13px] leading-5 text-zinc-500">
                {description}
              </DialogDescription>
            ) : null}
            <DialogClose asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon"
                disabled={dismissDisabled}
                aria-label="Close"
                className="absolute right-4 top-3.5 text-zinc-400 hover:bg-zinc-100 hover:text-zinc-900"
              >
                <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
              </Button>
            </DialogClose>
          </DialogHeader>

          <div className="min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-5 sm:px-6">
            {children}
          </div>

          <DialogFooter className="shrink-0 flex-row items-center justify-end gap-2 border-t border-zinc-100 px-5 py-4 sm:space-x-0 sm:px-6">
            {footer}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
