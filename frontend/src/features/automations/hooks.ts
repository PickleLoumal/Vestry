import {
  CHAT_SESSION_LIST_INVALIDATED_EVENT,
  invalidateChatSessionList,
} from '@/features/chat/sessionListLifecycle'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect } from 'react'
import {
  createAutomation,
  deleteAutomation,
  getAutomation,
  getAutomationMemory,
  getAutomationRunPreview,
  getUnreadAutomationRunCount,
  inferAutomationGrants,
  listAutomationRuns,
  listAutomationSkills,
  listAutomationToolCapabilities,
  listAutomations,
  markAutomationRunReviewed,
  pauseAutomation,
  resetAutomationMemory,
  resumeAutomation,
  runAutomationNow,
  updateAutomation,
} from './api'
import type { Automation, AutomationGrantInferenceInput, AutomationUpsertInput } from './types'

export const automationKeys = {
  all: ['automations'] as const,
  list: () => [...automationKeys.all, 'list'] as const,
  detail: (id: string) => [...automationKeys.all, 'detail', id] as const,
  runs: (id: string) => [...automationKeys.all, 'runs', id] as const,
  runPreview: (sessionId: string) => [...automationKeys.all, 'run-preview', sessionId] as const,
  memory: (id: string) => [...automationKeys.all, 'memory', id] as const,
  unreadRunCount: () => [...automationKeys.all, 'runs', 'unread-count'] as const,
  skills: () => [...automationKeys.all, 'skills'] as const,
  tools: () => [...automationKeys.all, 'tools'] as const,
}

async function invalidateAutomationData(queryClient: ReturnType<typeof useQueryClient>) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: automationKeys.list() }),
    queryClient.invalidateQueries({ queryKey: automationKeys.unreadRunCount() }),
  ])
}

async function invalidateAutomationDetail(
  queryClient: ReturnType<typeof useQueryClient>,
  automationId: string
) {
  await Promise.all([
    invalidateAutomationData(queryClient),
    queryClient.invalidateQueries({ queryKey: automationKeys.detail(automationId) }),
  ])
}

export function useAutomations() {
  return useQuery({
    queryKey: automationKeys.list(),
    queryFn: listAutomations,
    staleTime: 10_000,
    refetchInterval: 60_000,
  })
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
  return useQuery({
    queryKey: automationKeys.runs(automationId),
    queryFn: () => listAutomationRuns(automationId),
    enabled: Boolean(automationId),
    refetchInterval: (query) => {
      const runs = query.state.data
      if (runs?.some((run) => run.status === 'queued' || run.status === 'running')) {
        return 5_000
      }
      return runs?.some((run) => run.status === 'needs_approval') ? 15_000 : 60_000
    },
  })
}

export function useAutomationRunPreview(
  sessionId: string,
  options?: { refetchInterval?: number | false }
) {
  return useQuery({
    queryKey: automationKeys.runPreview(sessionId),
    queryFn: () => getAutomationRunPreview(sessionId),
    enabled: Boolean(sessionId),
    refetchInterval: options?.refetchInterval ?? false,
  })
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

export function useUnreadAutomationRunCount(options?: { refetchInterval?: number | false }) {
  const queryClient = useQueryClient()
  const query = useQuery({
    queryKey: automationKeys.unreadRunCount(),
    queryFn: getUnreadAutomationRunCount,
    staleTime: 5_000,
    refetchInterval: options?.refetchInterval ?? 30_000,
  })
  useEffect(() => {
    const refreshUnreadRuns = () => {
      void queryClient.invalidateQueries({ queryKey: automationKeys.unreadRunCount() })
    }
    window.addEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshUnreadRuns)
    return () => {
      window.removeEventListener(CHAT_SESSION_LIST_INVALIDATED_EVENT, refreshUnreadRuns)
    }
  }, [queryClient])
  return query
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
    onSuccess: async (_result, variables) => {
      await Promise.all([
        invalidateAutomationData(queryClient),
        queryClient.invalidateQueries({ queryKey: automationKeys.detail(variables.id) }),
      ])
    },
  })
}

export function useDeleteAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteAutomation,
    onSuccess: () => invalidateAutomationData(queryClient),
  })
}

export function useRunAutomationNow() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: runAutomationNow,
    onSuccess: () => {
      invalidateChatSessionList()
      return invalidateAutomationData(queryClient)
    },
  })
}

export function usePauseAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: pauseAutomation,
    onSuccess: (_result, automationId) => invalidateAutomationDetail(queryClient, automationId),
  })
}

export function useResumeAutomation() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: resumeAutomation,
    onSuccess: (_result, automationId) => invalidateAutomationDetail(queryClient, automationId),
  })
}

export function useInferAutomationGrants() {
  return useMutation({
    mutationFn: (input: AutomationGrantInferenceInput) => inferAutomationGrants(input),
  })
}

export function useMarkAutomationRunReviewed() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: markAutomationRunReviewed,
    onSuccess: () => {
      invalidateChatSessionList()
      return queryClient.invalidateQueries({ queryKey: [...automationKeys.all, 'runs'] })
    },
  })
}
