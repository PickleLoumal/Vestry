import { useUserAuth } from '@/contexts/UserAuthContext'
import { userClient } from '@/lib/userClient'
import { useCallback, useEffect, useState } from 'react'
import { VESTRY_PLUGINS, type VestryPlugin } from './catalog'

export type { ConfigurePluginsInstallationsInstallationIdConnectorsConnectorIdPutMutationBody as PluginConnectionRequest } from '@/shared/api/generated/endpoints/plugin-platform/plugin-platform'
export type {
  CatalogPage as PluginCatalogPage,
  ConnectionPage as PluginConnectionPage,
  ConnectorView as PluginConnector,
  PluginView as PlatformPlugin,
  SavedConnectionView as SavedPluginConnection,
} from '@/shared/api/generated/model'

import type {
  ConnectorView,
  PluginView as PlatformPlugin,
  CatalogPage as PluginCatalogPage,
} from '@/shared/api/generated/model'

export type ToolApprovalMode = ConnectorView['approval_mode']

export const PLUGIN_ROOT = '/plugins'

export function pluginView(entry: PlatformPlugin): VestryPlugin {
  const builtin = entry.builtin && VESTRY_PLUGINS.find((item) => item.id === entry.id)
  if (builtin) return builtin
  const visual = VESTRY_PLUGINS[0]
  return {
    id: entry.id,
    name: entry.name,
    description: entry.description,
    overview: entry.overview || entry.description,
    developer: entry.publisher || 'Plugin publisher',
    category: 'Installed plugins',
    capabilities: [
      ...(entry.connectors.length ? ['Tools'] : []),
      ...(entry.skills.length ? ['Skills'] : []),
    ],
    prompts: ['Help me use this plugin'],
    appHref: `/plugins/${encodeURIComponent(entry.id)}`,
    logo: visual.logo,
    previewBackground: visual.previewBackground,
    promptAccent: visual.promptAccent,
    skills: entry.skills.map((skill) => ({
      name: skill.name || skill.id,
      description: skill.description,
    })),
    installation: entry,
  }
}

export function usePluginCatalog(query: string, offset = 0, enabled = true, scope = 'personal') {
  const { me, status } = useUserAuth()
  const owner = status === 'authed' ? me?.id : undefined
  const [page, setPage] = useState<PluginCatalogPage | null>(null)
  const [pageKey, setPageKey] = useState('')
  const key = JSON.stringify([owner, query, offset, scope])
  const [error, setError] = useState(false)
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!enabled || !owner) {
      setPage(null)
      return
    }
    const controller = new AbortController()
    setError(false)
    const timer = window.setTimeout(
      () => {
        const parameters = new URLSearchParams({
          q: query,
          offset: String(offset),
          limit: '50',
          scope,
        })
        void userClient
          .get<PluginCatalogPage>(`${PLUGIN_ROOT}/catalog?${parameters}`, {
            signal: controller.signal,
          })
          .then((value) => {
            if (!controller.signal.aborted) {
              setPage(value)
              setPageKey(key)
            }
          })
          .catch(() => {
            if (!controller.signal.aborted) setError(true)
          })
      },
      query ? 150 : 0
    )
    return () => {
      window.clearTimeout(timer)
      controller.abort()
    }
  }, [query, offset, enabled, scope, revision, owner, key])
  const reload = useCallback(() => setRevision((value) => value + 1), [])
  return { page: key === pageKey ? page : null, error, reload }
}
