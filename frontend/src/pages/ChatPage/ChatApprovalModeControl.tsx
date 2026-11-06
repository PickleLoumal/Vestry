import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { customFetch } from '@/shared/api/fetcher'
import type { ProposalApprovalPreferences } from '@/shared/api/generated/model'
import { ZapIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import * as DropdownMenu from '@radix-ui/react-dropdown-menu'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import {
  CodexApprovalCheckIcon,
  DelegatedAdvisorIcon,
  ReviewApprovalIcon,
} from './ChatApprovalModeIcons'
import './ChatApprovalModeControl.css'

const endpoint = '/agents/proposal-approval-preferences'
const modes = [
  {
    mode: 'manual',
    label: 'Ask for approval',
    description: 'Review before execution.',
  },
  {
    mode: 'approve_for_me',
    label: 'Approve for me',
    description: 'Show proposed changes and approve them automatically.',
  },
  {
    mode: 'unlimited',
    label: 'Unlimited',
    description: 'Apply changes directly, without preview cards.',
  },
] as const

export function ChatApprovalModeControl() {
  const { me } = useUserAuth()
  const client = useQueryClient()
  const [open, setOpen] = useState(false)
  const queryKey = [endpoint, me?.id]
  const preference = useQuery({
    queryKey,
    enabled: Boolean(me?.id),
    queryFn: () => customFetch<ProposalApprovalPreferences>(endpoint),
  })
  const save = useMutation({
    mutationFn: (mode: ProposalApprovalPreferences['mode']) =>
      customFetch<ProposalApprovalPreferences>(endpoint, { method: 'PUT', body: { mode } }),
    onSuccess: (value) => {
      client.setQueryData(queryKey, value)
      setOpen(false)
    },
  })
  const selected = modes.find(({ mode }) => mode === preference.data?.mode)

  return (
    <DropdownMenu.Root open={open} onOpenChange={setOpen} modal={false}>
      <Tooltip triggerPopupOpen={open}>
        <TooltipTrigger asChild>
          <DropdownMenu.Trigger asChild>
            <button
              type="button"
              aria-label={`Approval mode: ${selected?.label ?? 'Loading'}`}
              aria-busy={save.isPending}
              data-mode={selected?.mode}
              disabled={!me?.id || preference.isLoading || save.isPending}
              className="codex-approval codex-approval-trigger"
            >
              {selected?.mode === 'unlimited' ? (
                <HugeiconsIcon icon={ZapIcon} size={20} strokeWidth={1.5} aria-hidden />
              ) : selected?.mode === 'manual' ? (
                <ReviewApprovalIcon />
              ) : (
                <DelegatedAdvisorIcon />
              )}
              <span className="whitespace-nowrap">
                {selected?.label ?? 'Approval mode'}
                {selected?.mode === 'unlimited' && <sup className="codex-approval-beta">BETA</sup>}
              </span>
            </button>
          </DropdownMenu.Trigger>
        </TooltipTrigger>
        {!open && (
          <TooltipContent side="top" className="mb-0.5">
            Change permissions
          </TooltipContent>
        )}
      </Tooltip>
      <DropdownMenu.Portal>
        <DropdownMenu.Content
          align="start"
          side="top"
          sideOffset={1}
          collisionPadding={6}
          className="codex-approval codex-approval-menu"
          aria-busy={save.isPending}
        >
          <div className="codex-approval-title">How should Vestry make changes?</div>
          <p className="px-2 pb-2 text-xs text-muted-foreground">
            Applies to your next message. Turning off automatic approval stops further automatic approvals.
          </p>
          {modes.map(({ mode, label, description }) => (
            <DropdownMenu.Item
              key={mode}
              aria-label={label}
              data-mode={mode}
              disabled={!preference.data || save.isPending}
              className="codex-approval-item"
              onSelect={(event) => {
                event.preventDefault()
                if (mode === selected?.mode) setOpen(false)
                else save.mutate(mode)
              }}
            >
              <div data-menu-row-content className="codex-approval-row">
                <span className="codex-approval-leading">
                  {mode === 'unlimited' ? (
                    <HugeiconsIcon
                      icon={ZapIcon}
                      size={20}
                      strokeWidth={1.5}
                      className="codex-approval-icon"
                      aria-hidden
                    />
                  ) : mode === 'manual' ? (
                    <ReviewApprovalIcon className="codex-approval-icon" />
                  ) : (
                    <DelegatedAdvisorIcon className="codex-approval-icon" />
                  )}
                </span>
                <div className="codex-approval-copy">
                  <span>
                    {label}
                    {mode === 'unlimited' && <sup className="codex-approval-beta">BETA</sup>}
                  </span>
                  <span className="codex-approval-description">{description}</span>
                </div>
                {selected?.mode === mode && (
                  <CodexApprovalCheckIcon className="codex-approval-icon codex-approval-check" />
                )}
              </div>
            </DropdownMenu.Item>
          ))}
          {(preference.isError || save.isError) && (
            <p className="pt-2 text-xs text-destructive" role="alert">
              Could not {save.isError ? 'save' : 'load'} approval mode.
              {preference.isError && (
                <button
                  type="button"
                  className="ml-1 underline"
                  onClick={() => void preference.refetch()}
                >
                  Retry
                </button>
              )}
            </p>
          )}
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  )
}
