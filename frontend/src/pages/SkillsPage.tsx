import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { Button } from '@/components/ui/Button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/Card'
import { Switch } from '@/components/ui/switch'
import { ApiError, customFetch } from '@/shared/api'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'

type SkillCatalogItem = {
  id: string
  displayName: string
  description: string
  whenToUse: string
  allowedTools: string[]
  enabledByDefault: boolean
  userEnabled: boolean
}

type SkillCatalogResponse = { items: SkillCatalogItem[] }

type UserSkillPreferences = { disabledIds: string[]; version: number }

function mapCatalogItem(raw: Record<string, unknown>): SkillCatalogItem {
  const tools = raw.allowed_tools
  return {
    id: String(raw.id ?? ''),
    displayName: String(raw.display_name ?? ''),
    description: String(raw.description ?? ''),
    whenToUse: String(raw.when_to_use ?? ''),
    allowedTools: Array.isArray(tools) ? tools.map((t) => String(t)) : [],
    enabledByDefault: Boolean(raw.enabled_by_default),
    userEnabled: Boolean(raw.user_enabled),
  }
}

async function fetchCatalog(): Promise<SkillCatalogResponse> {
  const raw = await customFetch<{ items: Record<string, unknown>[] }>('/agents/skills/catalog', {
    method: 'GET',
  })
  return { items: raw.items.map(mapCatalogItem) }
}

async function fetchPreferences(): Promise<UserSkillPreferences> {
  const raw = await customFetch<Record<string, unknown>>('/agents/skills/preferences', {
    method: 'GET',
  })
  const disabled = raw.disabled_ids
  return {
    disabledIds: Array.isArray(disabled) ? disabled.map((x) => String(x)) : [],
    version: typeof raw.version === 'number' ? raw.version : 1,
  }
}

async function putPreferences(body: { disabledIds: string[] }): Promise<UserSkillPreferences> {
  // biome-ignore lint/style/useNamingConvention: OpenAPI request body uses snake_case keys
  const wireBody = { disabled_ids: body.disabledIds }
  const raw = await customFetch<Record<string, unknown>>('/agents/skills/preferences', {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: wireBody,
  })
  const disabled = raw.disabled_ids
  return {
    disabledIds: Array.isArray(disabled) ? disabled.map((x) => String(x)) : [],
    version: typeof raw.version === 'number' ? raw.version : 1,
  }
}

export function SkillsPage() {
  const qc = useQueryClient()
  const [error, setError] = useState<string | null>(null)

  const catalogQuery = useQuery({
    queryKey: ['skills', 'catalog'],
    queryFn: fetchCatalog,
  })

  const prefsQuery = useQuery({
    queryKey: ['skills', 'preferences'],
    queryFn: fetchPreferences,
  })

  const savePrefs = useMutation({
    mutationFn: putPreferences,
    onSuccess: () => {
      setError(null)
      void qc.invalidateQueries({ queryKey: ['skills'] })
    },
    onError: (e: unknown) => {
      if (e instanceof ApiError && e.status === 503) {
        setError('Preferences storage is unavailable (memory service). Try again later.')
        return
      }
      setError(e instanceof Error ? e.message : 'Failed to save preferences')
    },
  })

  const disabledSet = useMemo(
    () => new Set(prefsQuery.data?.disabledIds ?? []),
    [prefsQuery.data?.disabledIds]
  )

  const toggleSkill = useCallback(
    (skillId: string, nextOn: boolean) => {
      const next = new Set(disabledSet)
      if (nextOn) {
        next.delete(skillId)
      } else {
        next.add(skillId)
      }
      savePrefs.mutate({ disabledIds: [...next] })
    },
    [disabledSet, savePrefs]
  )

  const loading = catalogQuery.isLoading || prefsQuery.isLoading

  return (
    <div className="flex min-h-0 flex-1 flex-col bg-white">
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Skills' }]} />
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-3xl space-y-6 p-6">
          <div>
            <h1 className="text-xl font-medium text-zinc-900">Runtime skills</h1>
            <p className="mt-1 text-sm text-zinc-600">
              Enable or disable Claude Code–style skills. The model only sees enabled skills in its
              discovery list; disabled skills are rejected if invoked.
            </p>
          </div>

          {error ? (
            <p className="text-sm text-red-600" role="alert">
              {error}
            </p>
          ) : null}

          {loading ? <p className="text-sm text-zinc-500">Loading…</p> : null}

          {catalogQuery.data?.items.map((item) => {
            const checked = item.userEnabled
            return (
              <Card key={item.id}>
                <CardHeader className="flex flex-row items-start justify-between space-y-0 pb-2">
                  <div>
                    <CardTitle className="text-base">{item.displayName}</CardTitle>
                    <CardDescription className="font-mono text-xs text-zinc-500">
                      {item.id}
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="text-xs text-zinc-500">{checked ? 'On' : 'Off'}</span>
                    <Switch
                      checked={checked}
                      disabled={savePrefs.isPending || !item.enabledByDefault}
                      onCheckedChange={(on) => toggleSkill(item.id, on)}
                      aria-label={`Toggle ${item.id}`}
                    />
                  </div>
                </CardHeader>
                <CardContent className="space-y-2 text-sm text-zinc-700">
                  {item.description ? <p>{item.description}</p> : null}
                  {item.whenToUse ? <p className="text-zinc-600">{item.whenToUse}</p> : null}
                  {item.allowedTools.length > 0 ? (
                    <p className="text-xs text-zinc-500">
                      Allowed tools: {item.allowedTools.join(', ')}
                    </p>
                  ) : null}
                </CardContent>
              </Card>
            )
          })}

          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={savePrefs.isPending}
            onClick={() => savePrefs.mutate({ disabledIds: [] })}
          >
            Reset to defaults
          </Button>
        </div>
      </div>
    </div>
  )
}
