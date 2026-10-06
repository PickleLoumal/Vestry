import { toastIcons } from '@/components/ui/toast-icons'
import { Button } from '@/components/ui/Button'
import { toast } from 'sonner'

export function showTransactionDeletedToast(description: string, undo: () => Promise<void>) {
  let undoing = false
  const toastId = toast.success('Transaction deleted', {
    icon: toastIcons.delete,
    description,
    duration: 5_000,
    cancel: (
      <Button
        size="xs"
        variant="outline"
        className="ml-auto"
        onClick={async (event) => {
          if (undoing) return
          undoing = true
          const button = event.currentTarget
          button.disabled = true
          button.setAttribute('aria-busy', 'true')
          try {
            await undo()
            toast.dismiss(toastId)
            toast.success('Transaction restored', { icon: toastIcons.undo })
          } catch (error) {
            undoing = false
            button.disabled = false
            button.removeAttribute('aria-busy')
            toast.error('Could not undo deletion', {
              description: error instanceof Error ? error.message : 'Please try again.',
            })
          }
        }}
      >
        Undo
      </Button>
    ),
  })
}
