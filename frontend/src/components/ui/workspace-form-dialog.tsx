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
  'h-9 rounded-lg border-border bg-background text-[13px] shadow-none focus-visible:border-subtle focus-visible:ring-2 focus-visible:ring-border'

export const workspaceFormLabelClassName = '!w-fit text-[13px] font-normal leading-5 text-strong'

export const workspaceFormHelperClassName = 'text-[12px] leading-4 text-subtle'

/** Add-account baseline shared by workspace forms that must match its compact geometry 1:1. */
export const workspaceAccountFormControlClassName =
  'box-border h-8 rounded-[9px] border border-border bg-background px-2.5 py-0 text-[13px] leading-5 text-foreground shadow-none transition-colors hover:bg-surface-soft focus-visible:border-border-strong focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong [&::-webkit-calendar-picker-indicator]:my-0 [&::-webkit-datetime-edit]:leading-5 [&::-webkit-datetime-edit-fields-wrapper]:p-0'

export const workspaceAccountFormSelectTriggerClassName = cn(
  workspaceAccountFormControlClassName,
  'flex items-center justify-between gap-2 text-left font-normal leading-5 [&_span]:leading-5 supports-[corner-shape:squircle]:rounded-[16.2px] supports-[corner-shape:squircle]:[corner-shape:squircle]'
)

export const workspaceAccountFormStyles = {
  header: 'shrink-0 space-y-1.5 px-5 pb-1.5 pt-5 pr-14 text-left',
  title: 'text-[14px] font-medium tracking-[-0.02em] text-foreground',
  description: 'text-[13px] text-muted-foreground',
  close: 'absolute right-4 top-4 text-subtle hover:bg-muted hover:text-foreground',
  body: 'scrollbar-hide min-h-0 flex-1 space-y-5 overflow-y-auto px-5 pb-4 pt-0',
  footer: 'shrink-0 flex-row items-center justify-end gap-2 px-5 py-3 sm:space-x-0',
} as const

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
  /** Match the compact Add account dialog shell exactly. */
  appearance?: 'default' | 'account'
  /** Keep the dialog title accessible while omitting the visible header region. */
  showHeader?: boolean
  contentProps?: Omit<
    ComponentPropsWithoutRef<typeof DialogContent>,
    'className' | 'children' | 'showClose' | 'overlayClassName' | 'motion'
  > & { 'data-testid'?: string }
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
  appearance = 'default',
  showHeader = true,
  contentProps,
}: WorkspaceFormDialogProps) {
  const accountAppearance = appearance === 'account'

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        showClose={false}
        motion={accountAppearance ? undefined : 'none'}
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
          {showHeader ? (
            <DialogHeader
              className={cn(
                accountAppearance
                  ? workspaceAccountFormStyles.header
                  : 'shrink-0 space-y-1.5 border-b border-border-soft px-5 py-4 pr-14 text-left sm:px-6'
              )}
            >
              <DialogTitle
                className={cn(
                  accountAppearance
                    ? workspaceAccountFormStyles.title
                    : 'text-base font-medium leading-none tracking-normal text-foreground'
                )}
              >
                {title}
              </DialogTitle>
              {description ? (
                <DialogDescription
                  className={cn(
                    accountAppearance
                      ? workspaceAccountFormStyles.description
                      : 'text-[13px] leading-5 text-muted-foreground'
                  )}
                >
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
                  className={cn(
                    accountAppearance
                      ? workspaceAccountFormStyles.close
                      : 'absolute right-4 top-3.5 text-subtle hover:bg-muted hover:text-foreground'
                  )}
                >
                  <HugeiconsIcon icon={Cancel01Icon} size={16} strokeWidth={1.7} aria-hidden />
                </Button>
              </DialogClose>
            </DialogHeader>
          ) : (
            <DialogTitle className="sr-only">{title}</DialogTitle>
          )}

          <div
            className={cn(
              accountAppearance
                ? workspaceAccountFormStyles.body
                : 'min-h-0 flex-1 space-y-5 overflow-y-auto px-5 py-5 sm:px-6',
              accountAppearance && !showHeader ? 'pt-5' : undefined
            )}
          >
            {children}
          </div>

          <DialogFooter
            className={cn(
              accountAppearance
                ? workspaceAccountFormStyles.footer
                : 'shrink-0 flex-row items-center justify-end gap-2 border-t border-border-soft px-5 py-4 sm:space-x-0 sm:px-6'
            )}
          >
            {footer}
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
