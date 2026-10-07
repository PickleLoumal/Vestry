import { Shimmer } from '@/components/ai-elements/shimmer'
import { toastIcons } from '@/components/ui/toast-icons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { useMemoryWiki } from '@/hooks/useMemoryFiles'
import type { WikiOrganization } from '@/shared/api/generated/model'
import { useMutationState } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { toast } from 'sonner'

export function MemoryOrganizationToast() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const { data } = useMemoryWiki(userId)
  const requests = useMutationState({
    filters: {
      mutationKey: ['memory-edit', userId],
      exact: true,
      predicate: (mutation) =>
        Boolean((mutation.state.variables as { rebuild?: boolean })?.rebuild),
    },
    select: (mutation) => mutation.state,
  })
  const request = requests.at(-1)
  const observedOrganization = useRef<string | null>(null)
  const notifiedOutcome = useRef<string | null>(null)
  const toastId = `memory-organization:${userId}`

  useEffect(() => {
    if (!userId) return
    const starting = request?.status === 'pending'
    const organization = data?.organization
    const organizationKey = `${userId}:${organization?.id}`
    const active = organization
      ? ['queued', 'preparing', 'organizing', 'reviewing', 'publishing'].includes(organization.stage ?? '')
      : data?.state === 'updating'
    if (starting || active) {
      const progress = starting ? undefined : (organization?.progress ?? undefined)
      const label = starting
        ? 'Organizing memory'
        : organization?.stage === 'queued' && !navigator.onLine
          ? 'Memory organization queued'
          : (organization?.detail ?? 'Organizing memory')
      toast.loading(
        <>
          {!starting && organization?.commentary && (
            <span className="mb-1 block max-w-sm text-sm font-normal text-foreground">
              {organization.commentary}
            </span>
          )}
          {progress === undefined ? (
            <Shimmer as="span" cadenced textSwapOnChange={false}>
              {label}
            </Shimmer>
          ) : (
            <>
              <span
                aria-hidden
                className="pointer-events-none absolute inset-y-0 left-0 -z-10 bg-zinc-100 transition-[width]"
                style={{ width: `${progress}%` }}
              />
              <span>{label}</span>
            </>
          )}
          <progress
            aria-label="Memory organization"
            max={100}
            value={progress}
            className="sr-only"
          />
        </>,
        {
          id: toastId,
          icon: undefined,
          className: 'isolate overflow-hidden',
          duration: Number.POSITIVE_INFINITY,
          description: undefined,
        }
      )
      if (starting) observedOrganization.current = null
      else if (organization) observedOrganization.current = organizationKey
      return
    }
    const options = {
      id: toastId,
      icon: undefined,
      className: undefined,
      description: undefined,
      duration: 3_000,
    }
    if (request?.status === 'error' && observedOrganization.current === null) {
      const requestKey = `${userId}:request:${request.submittedAt}`
      if (notifiedOutcome.current !== requestKey) {
        notifiedOutcome.current = requestKey
        toast.error('Could not start memory organization', options)
      }
      return
    }
    if (data && !organization) {
      // A restarted backend or reset has no active organization to poll.
      // Retire the previous infinite loading toast without claiming success.
      if (observedOrganization.current !== null) toast.dismiss(toastId)
      observedOrganization.current = null
      return
    }
    const acceptedId = request?.status === 'success' ? (request.data as WikiOrganization)?.id : null
    if (
      !organization ||
      notifiedOutcome.current === organizationKey ||
      (observedOrganization.current !== organizationKey && acceptedId !== organization.id)
    )
      return
    if (organization.stage === 'completed') {
      notifiedOutcome.current = organizationKey
      toast.success(organization.detail ?? 'Memory organized', {
        ...options,
        icon: toastIcons.organize,
      })
    } else if (organization.stage === 'failed' || organization.stage === 'cancelled') {
      notifiedOutcome.current = organizationKey
      const showOutcome = organization.updated_topics?.length ? toast.warning : toast.error
      showOutcome(
        organization.stage === 'failed'
          ? organization.updated_topics?.length
            ? organization.detail ?? 'Some topics still need review'
            : 'Could not organize memory'
          : 'Memory organization stopped',
        options
      )
    }
  }, [data, request, toastId, userId])

  useEffect(
    () => () => {
      toast.dismiss(toastId)
    },
    [toastId]
  )

  return null
}
