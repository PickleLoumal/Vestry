import { toastIcons } from '@/components/ui/toast-icons'
import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { AutomationForm } from '@/features/automations/AutomationForm'
import {
  useAutomation,
  useCreateAutomation,
  useUpdateAutomation,
} from '@/features/automations/hooks'
import type { AutomationUpsertInput } from '@/features/automations/types'
import { WorkflowCircle06Icon } from '@hugeicons/core-free-icons'
import { useNavigate, useParams } from 'react-router'
import { toast } from 'sonner'

export function AutomationFormPage() {
  const { id = '' } = useParams<{ id?: string }>()
  const navigate = useNavigate()
  const isEditing = Boolean(id)
  const automation = useAutomation(id)
  const createAutomation = useCreateAutomation()
  const updateAutomation = useUpdateAutomation()

  const returnPath = isEditing ? `/automations/${encodeURIComponent(id)}` : '/automations'

  if (isEditing && automation.isLoading) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-background font-sans text-foreground">
        <AccountsWorkspaceHeader
          breadcrumbs={[
            { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
            { label: 'Edit automation' },
          ]}
        />
        <main className="vestry-page-container flex min-h-0 flex-1 items-center justify-center p-6 text-[13px] text-muted-foreground">
          Loading automation…
        </main>
      </div>
    )
  }

  if (isEditing && !automation.data) {
    return (
      <div className="flex min-h-0 flex-1 flex-col bg-background font-sans text-foreground">
        <AccountsWorkspaceHeader
          breadcrumbs={[
            { label: 'Automations', to: '/automations', icon: WorkflowCircle06Icon },
            { label: 'Edit automation' },
          ]}
        />
        <main className="vestry-page-container flex min-h-0 flex-1 flex-col items-center justify-center p-6 text-center">
          <p className="text-[13px] text-red-ink">Automation could not be loaded.</p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-4"
            onClick={() => navigate('/automations')}
          >
            Back to automations
          </Button>
        </main>
      </div>
    )
  }

  const submitAutomation = async (input: AutomationUpsertInput) => {
    try {
      if (isEditing) {
        await updateAutomation.mutateAsync({ id, input })
        toast.success('Automation updated', { icon: toastIcons.edit })
        navigate(returnPath)
        return
      }

      const created = await createAutomation.mutateAsync(input)
      toast.success('Automation created', { icon: toastIcons.add })
      navigate(`/automations/${encodeURIComponent(created.id)}`)
    } catch (error) {
      toast.error(isEditing ? 'Could not update automation' : 'Could not create automation', {
        description: error instanceof Error ? error.message : 'Try again in a moment.',
      })
    }
  }

  return (
    <AutomationForm
      automation={automation.data ?? null}
      saving={createAutomation.isPending || updateAutomation.isPending}
      onCancel={() => navigate(returnPath)}
      onSubmit={submitAutomation}
    />
  )
}
