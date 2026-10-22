import { useStartupPhase } from '@/components/desktop/startupTiming'
import { VestryLogoShimmer } from '@/components/brand/VestryLogoShimmer'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { hasPendingOnboardingCompletion } from '@/shared/userStorage'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect } from 'react'
import { Navigate, Outlet, useLocation } from 'react-router'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

export const onboardingQueryKey = (userId: string) => ['onboarding', 'state', userId] as const

interface OnboardingContextValue {
  state: OnboardingState
  refresh: () => Promise<void>
  updateState: (state: OnboardingState) => void
}

const OnboardingContext = createContext<OnboardingContextValue | null>(null)

export function useOnboarding() {
  const value = useContext(OnboardingContext)
  if (!value) throw new Error('useOnboarding must be used inside OnboardingGate')
  return value
}

export function OnboardingGate() {
  const { me } = useUserAuth()
  const location = useLocation()
  const userId = me?.id ?? ''
  const queryClient = useQueryClient()
  const stateQuery = useQuery({
    queryKey: onboardingQueryKey(userId),
    queryFn: onboardingApi.getState,
    enabled: Boolean(userId),
  })
  useStartupPhase('workspace_ready', stateQuery.data?.status === 'completed')
  const startMutation = useMutation({
    mutationFn: onboardingApi.start,
    onSuccess: (state) => queryClient.setQueryData(onboardingQueryKey(userId), state),
  })

  useEffect(() => {
    if (stateQuery.data?.status === 'not_started' && startMutation.isIdle) {
      startMutation.mutate()
    }
  }, [startMutation, stateQuery.data?.status])

  const refresh = useCallback(async () => {
    const next = await onboardingApi.getState()
    queryClient.setQueryData(onboardingQueryKey(userId), next)
  }, [queryClient, userId])
  const updateState = useCallback(
    (state: OnboardingState) => queryClient.setQueryData(onboardingQueryKey(userId), state),
    [queryClient, userId]
  )

  if (
    !stateQuery.isError &&
    !startMutation.isError &&
    (stateQuery.isPending ||
      stateQuery.data?.status === 'not_started' ||
      startMutation.isPending)
  ) {
    return (
      <output
        className="flex min-h-screen items-center justify-center bg-shell-muted"
        aria-label="Preparing your workspace"
      >
        <VestryLogoShimmer
          className="size-16 text-disabled"
          ariaLabel="Vestry is preparing your workspace"
        />
      </output>
    )
  }

  if (stateQuery.isError || startMutation.isError || !stateQuery.data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-shell-muted px-6 text-sm text-secondary-text">
        We could not load your setup. Refresh to try again.
      </div>
    )
  }

  const isOnboardingRoute = location.pathname === '/onboarding'
  if (stateQuery.data.status !== 'completed' && !isOnboardingRoute) {
    return <Navigate to="/onboarding" replace />
  }
  if (
    stateQuery.data.status === 'completed' &&
    isOnboardingRoute &&
    !hasPendingOnboardingCompletion(userId)
  ) {
    return <Navigate to="/chat" replace />
  }

  return (
    <OnboardingContext.Provider value={{ state: stateQuery.data, refresh, updateState }}>
      <Outlet />
    </OnboardingContext.Provider>
  )
}
