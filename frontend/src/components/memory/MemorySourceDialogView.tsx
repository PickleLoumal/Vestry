import { ConversationSourceLink } from './ConversationSourceLink'
import { MemoryContent } from './MemoryContent'
import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import type { WikiSource } from '@/shared/api/generated/model'

/** Shared source presentation; callers retain ownership of current vs pinned reads. */
export function MemorySourceDialogView({
  source,
  onClose,
  content,
  isPending,
  isError,
  onRetry,
  errorMessage,
}: {
  source: WikiSource | null
  onClose: () => void
  content?: string
  isPending: boolean
  isError: boolean
  onRetry: () => void
  errorMessage: string
}) {
  const sessionId =
    source?.path.startsWith('sessions/') && source.path.endsWith('.jsonl')
      ? source.path.slice(9, -6)
      : null
  return (
    <Dialog
      open={source !== null}
      onOpenChange={(open) => {
        if (!open) onClose()
      }}
    >
      <DialogContent className="max-w-2xl" showClose aria-describedby={undefined}>
        <DialogTitle className="pr-8">
          {sessionId ? (
            <ConversationSourceLink sessionId={sessionId} variant="title" />
          ) : (
            (source?.label ?? 'Source')
          )}
        </DialogTitle>
        {sessionId && (
          <DialogDescription className="text-sm text-muted-foreground">
            {source?.label}
          </DialogDescription>
        )}
        <div className="max-h-[65vh] min-w-0 overflow-y-auto">
          {isPending ? (
            <Skeleton className="h-24 w-full" />
          ) : isError ? (
            <div role="alert" className="text-sm">
              {errorMessage}{' '}
              <Button variant="ghost" onClick={onRetry}>
                Retry
              </Button>
            </div>
          ) : (
            <MemoryContent content={content ?? ''} path={source?.path ?? ''} />
          )}
        </div>
      </DialogContent>
    </Dialog>
  )
}
