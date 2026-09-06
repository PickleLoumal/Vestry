import { invalidateChatSessionList } from '@/features/chat/sessionListLifecycle'
import {
  type QueryClient,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query'
import {
  createAutomation,
  deleteAutomation,
  getAutomation,
  getAutomationMemory,
  getUnreadAutomationRunCount,
  listAutomationRuns,
  listAutomationSkills,
  listAutomationToolCapabilities,
  listAutomations,
  markAllAutomationRunsReviewed,
  markAutomationRunReviewed,
  pauseAutomation,
  resetAutomationMemory,
  resumeAutomation,
  runAutomationNow,
  updateAutomation,
} from './api'
import type { Automation, AutomationUpsertInput } from './types'

export const automationKeys = {
  all: ['automations'] as const,
  list: () => [...automationKeys.all, 'list'] as const,
  detail: (id: string) => [...automationKeys.all, 'detail', id] as const,
  runs: (id: string) => [...automationKeys.all, 'runs', id] as const,
  memory: (id: string) => [...automationKeys.all, 'memory', id] as const,
  unreadRunCount: () => [...automationKeys.all, 'runs', 'unread-count'] as const,
  skills: () => [...automationKeys.all, 'skills'] as const,
  tools: () => [...automationKeys.all, 'tools'] as const,
}

async function invalidateAutomationData(queryClient: QueryClient) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: automationKeys.list() }),
    queryClient.invalidateQueries({ queryKey: automationKeys.unreadRunCount() }),
  ])
}

export async function invalidateAutomationProjection(
  queryClient: QueryClient,
  automationId: string
) {
  await Promise.all([
    invalidateAutomationData(queryClient),
    queryClient.invalidateQueries({ queryKey: automationKeys.detail(automationId) }),
    queryClient.invalidateQueries({ queryKey: automationKeys.runs(automationId) }),
    queryClient.invalidateQueries({ queryKey: automationKeys.memory(automationId) }),
  ])
}

export function useAutomations() {
  return useQuery({
    queryKey: automationKeys.list(),
    queryFn: listAutomations,
    staleTime: 10_000,
  })
}

export function automationRunsQueryOptions(automationId: string) {
  return {
    queryKey: automationKeys.runs(automationId),
    queryFn: () => listAutomationRuns(automationId),
    enabled: Boolean(automationId),
  }
}

export function useAutomation(automationId: string) {
  const queryClient = useQueryClient()
  return useQuery({
    queryKey: automationKeys.detail(automationId),
    queryFn: () => getAutomation(automationId),
    enabled: Boolean(automationId),
    placeholderData: () =>
      queryClient
        .getQueryData<Automation[]>(automationKeys.list())
        ?.find((automation) => automation.id === automationId),
  })
}

export function useAutomationRuns(automationId: string) {
  return useQuery(automationRunsQueryOptions(automationId))
}

export function useAutomationRunQueries(automationIds: string[]) {
  return useQueries({ queries: automationIds.map(automationRunsQueryOptions) })
}

export function invalidateAutomationState(queryClient: QueryClient) {
  return queryClient.invalidateQueries({ queryKey: automationKeys.all })
}

export function useAutomationMemory(automationId: string) {
  return useQuery({
    queryKey: automationKeys.memory(automationId),
    queryFn: () => getAutomationMemory(automationId),
    enabled: Boolean(automationId),
  })
}

export function useResetAutomationMemory() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: resetAutomationMemory,
    onSuccess: (_result, automationId) =>
      queryClient.invalidateQueries({ queryKey: automationKeys.memory(automationId) }),
  })
}

export function useUnreadAutomationRunCount() {
  return useQuery({
    queryKey: automationKeys.unreadRunCount(),
    queryFn: getUnreadAutomationRunCount,
    staleTime: 5_000,
  })
}

export function useAutomationSkills(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: automationKeys.skills(),
    queryFn: listAutomationSkills,
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  })
}

export function useAutomationToolCapabilities(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: automationKeys.tools(),
    queryFn: listAutomationToolCapabilities,
    staleTime: 5 * 60_000,
    enabled: options?.enabled ?? true,
  })
}

export function useCreateAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: AutomationUpsertInput) => createAutomation(input),
    onSuccess: () => invalidateAutomationData(queryClient),
  })
}

export function useUpdateAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, input }: { id: string; input: AutomationUpsertInput }) =>
      updateAutomation(id, input),
    onSuccess: (_result, variables) => invalidateAutomationProjection(queryClient, variables.id),
  })
}

export function useDeleteAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteAutomation,
    onSuccess: (_result, automationId) => invalidateAutomationProjection(queryClient, automationId),
  })
}

export function useRunAutomationNow() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: runAutomationNow,
    onSuccess: (_result, automationId) => {
      invalidateChatSessionList()
      return invalidateAutomationProjection(queryClient, automationId)
    },
  })
}

export function usePauseAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: pauseAutomation,
    onSuccess: (_result, automationId) => invalidateAutomationProjection(queryClient, automationId),
  })
}

export function useResumeAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: resumeAutomation,
    onSuccess: (_result, automationId) => invalidateAutomationProjection(queryClient, automationId),
  })
}

export function useMarkAutomationRunReviewed() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: markAutomationRunReviewed,
    onSuccess: (run) => {
      invalidateChatSessionList()
      return invalidateAutomationProjection(queryClient, run.automation_id)
    },
  })
}

export function useMarkAllAutomationRunsReviewed() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: markAllAutomationRunsReviewed,
    // Refresh partial successes as well, without hiding runs that failed to update.
    onSettled: (_result, _error, automationId) => {
      invalidateChatSessionList()
      return invalidateAutomationProjection(queryClient, automationId)
    },
  })
}
