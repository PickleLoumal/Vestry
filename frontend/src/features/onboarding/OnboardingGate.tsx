import { VestryLogoShimmer } from '@/components/brand/VestryLogoShimmer'
import { ArrowRight01Icon } from '@/components/common/sharpArrowIcons'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { HugeiconsIcon } from '@hugeicons/react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import { Navigate, Outlet, useLocation, useNavigate } from 'react-router'
import { onboardingApi } from './api'
import type { OnboardingState } from './types'

export const onboardingQueryKey = (userId: string) => ['onboarding', 'state', userId] as const
const ONBOARDING_PAUSE_KEY_PREFIX = 'vestry:onboarding-paused:'

interface OnboardingContextValue {
  state: OnboardingState
  pause: () => void
  resume: () => void
  refresh: () => Promise<void>
  updateState: (state: OnboardingState) => void
}

const OnboardingContext = createContext<OnboardingContextValue | null>(null)

function pauseStorageKey(userId: string) {
  return `${ONBOARDING_PAUSE_KEY_PREFIX}${userId}`
}

function readPaused(userId: string) {
  try {
    return window.sessionStorage.getItem(pauseStorageKey(userId)) === '1'
  } catch {
    return false
  }
}

export function useOnboarding() {
  const value = useContext(OnboardingContext)
  if (!value) throw new Error('useOnboarding must be used inside OnboardingGate')
  return value
}

function isOnboardingEnabled() {
  // Onboarding is temporarily opt-in so new users enter the main app immediately.
  return import.meta.env.VITE_ONBOARDING_ENABLED === 'true'
}

function BypassedOnboardingGate() {
  const location = useLocation()
  if (location.pathname === '/onboarding') {
    return <Navigate to="/chat" replace />
  }
  return <Outlet />
}

export function OnboardingGate() {
  return isOnboardingEnabled() ? <EnabledOnboardingGate /> : <BypassedOnboardingGate />
}

function EnabledOnboardingGate() {
  const { me } = useUserAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const userId = me?.id ?? ''
  const queryClient = useQueryClient()
  const [paused, setPaused] = useState(() => readPaused(userId))
  const stateQuery = useQuery({
    queryKey: onboardingQueryKey(userId),
    queryFn: onboardingApi.getState,
    enabled: Boolean(userId),
  })
  const startMutation = useMutation({
    mutationFn: onboardingApi.start,
    onSuccess: (state) => {
      queryClient.setQueryData(onboardingQueryKey(userId), state)
    },
  })

  useEffect(() => {
    if (stateQuery.data?.status === 'not_started' && startMutation.isIdle) {
      startMutation.mutate()
    }
  }, [startMutation, stateQuery.data?.status])

  const pause = useCallback(() => {
    try {
      window.sessionStorage.setItem(pauseStorageKey(userId), '1')
    } catch {
      /* The in-memory state still pauses onboarding when storage is unavailable. */
    }
    setPaused(true)
  }, [userId])
  const resume = useCallback(() => {
    try {
      window.sessionStorage.removeItem(pauseStorageKey(userId))
    } catch {
      /* The in-memory state still resumes onboarding when storage is unavailable. */
    }
    setPaused(false)
  }, [userId])
  const refresh = useCallback(async () => {
    const next = await onboardingApi.getState()
    queryClient.setQueryData(onboardingQueryKey(userId), next)
  }, [queryClient, userId])
  const updateState = useCallback(
    (state: OnboardingState) => {
      queryClient.setQueryData(onboardingQueryKey(userId), state)
    },
    [queryClient, userId]
  )
  if (
    stateQuery.isPending ||
    stateQuery.data?.status === 'not_started' ||
    startMutation.isPending
  ) {
    if (location.pathname === '/onboarding') {
      return <div className="min-h-screen bg-white" aria-hidden />
    }
    return (
      <output
        className="flex min-h-screen items-center justify-center bg-[#f3f3f4]"
        aria-label="Preparing your workspace"
      >
        <VestryLogoShimmer
          className="size-16 text-zinc-300"
          ariaLabel="Vestry is preparing your workspace"
        />
      </output>
    )
  }

  if (stateQuery.isError || startMutation.isError || !stateQuery.data) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-[#f3f3f4] px-6 text-sm text-zinc-600">
        We could not load your setup. Refresh to try again.
      </div>
    )
  }

  const isOnboardingRoute = location.pathname === '/onboarding'
  if (stateQuery.data.status !== 'completed' && !isOnboardingRoute && !paused) {
    return <Navigate to="/onboarding" replace />
  }
  const contextValue = {
    state: stateQuery.data,
    pause,
    resume,
    refresh,
    updateState,
  }

  return (
    <OnboardingContext.Provider value={contextValue}>
      <Outlet />
      {paused && stateQuery.data.status !== 'completed' && !isOnboardingRoute ? (
        <button
          type="button"
          className="fixed bottom-5 right-5 z-[200] inline-flex h-10 items-center gap-2 rounded-full border border-zinc-200 bg-white px-4 text-[12px] font-semibold text-zinc-800 shadow-[0_16px_42px_-18px_rgba(24,24,27,0.38)] transition-transform hover:-translate-y-0.5 hover:border-zinc-300 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-400 focus-visible:ring-offset-2"
          onClick={() => {
            resume()
            navigate('/onboarding')
          }}
        >
          continue setup
          <HugeiconsIcon icon={ArrowRight01Icon} size={13} strokeWidth={1.8} aria-hidden />
        </button>
      ) : null}
    </OnboardingContext.Provider>
  )
}
