import { Button } from '@/components/ui/Button'
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/components/ui/dialog'
import { userClient } from '@/lib/userClient'
import { useEffect, useState } from 'react'
import {
  PLUGIN_ROOT,
  type PlatformPlugin,
  type PluginConnectionPage,
  type PluginConnectionRequest,
  type PluginConnector,
  type SavedPluginConnection,
  type ToolApprovalMode,
} from './platformApi'

const INPUT = 'w-full rounded-md border border-token-border bg-transparent p-2 text-sm'

function message(error: unknown) {
  return error instanceof Error ? error.message : 'Could not complete this request.'
}

export function InstallPlugin({ onInstalled }: { onInstalled: () => void }) {
  const [open, setOpen] = useState(false)
  const [manifest, setManifest] = useState('')
  const [archive, setArchive] = useState<File | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function install() {
    setBusy(true)
    setError('')
    try {
      if (archive) {
        if (archive.size > 32 * 1024 * 1024)
          throw new Error('Plugin archive must be 32 MB or smaller.')
        await userClient.post(`${PLUGIN_ROOT}/packages`, archive, {
          headers: { 'Content-Type': 'application/zip' },
        })
      } else {
        await userClient.post(`${PLUGIN_ROOT}/installations`, { manifest: JSON.parse(manifest) })
      }
      setManifest('')
      setArchive(null)
      setOpen(false)
      onInstalled()
    } catch (cause) {
      setError(message(cause))
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <Button type="button" onClick={() => setOpen(true)}>
        Install plugin
      </Button>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent>
          <DialogTitle>Install plugin</DialogTitle>
          <DialogDescription>
            Choose a plugin ZIP or paste its manifest. Connections are configured separately after
            installation. Install only packages from publishers you trust.
          </DialogDescription>
          <label className="space-y-2">
            Plugin ZIP
            <input
              type="file"
              accept=".zip,application/zip"
              onChange={(event) => setArchive(event.target.files?.[0] || null)}
            />
          </label>
          <label className="space-y-2">
            Plugin manifest
            <textarea
              className={`${INPUT} min-h-56 font-mono`}
              disabled={Boolean(archive)}
              value={manifest}
              onChange={(event) => setManifest(event.target.value)}
              spellCheck={false}
            />
          </label>
          {error && (
            <p role="alert" className="text-sm">
              {error}
            </p>
          )}
          <Button
            type="button"
            disabled={busy || (!manifest.trim() && !archive)}
            onClick={() => void install()}
          >
            {busy ? 'Installing…' : 'Install'}
          </Button>
        </DialogContent>
      </Dialog>
    </>
  )
}

function ConnectorEditor({
  installationId,
  installationGeneration,
  connector,
  onChange,
}: {
  installationId: string
  installationGeneration: number
  connector: PluginConnector
  onChange: () => void
}) {
  const [label, setLabel] = useState(connector.account_label || '')
  const [token, setToken] = useState('')
  const [selected, setSelected] = useState(connector.connection_id || 'new')
  const [accounts, setAccounts] = useState<SavedPluginConnection[]>([])
  const [nextOffset, setNextOffset] = useState<number | null>(null)
  const [accountOffset, setAccountOffset] = useState(0)
  const [accountsLoading, setAccountsLoading] = useState(false)
  const [destination, setDestination] = useState(
    connector.config.url || connector.config.command || ''
  )
  const [argumentsText, setArgumentsText] = useState(JSON.stringify(connector.config.args || []))
  const [allowedTools, setAllowedTools] = useState(
    (connector.tool_policy.enabled_tools || []).join('\n')
  )
  const [allowAllTools, setAllowAllTools] = useState(connector.tool_policy.enabled_tools == null)
  const [blockedTools, setBlockedTools] = useState(
    (connector.tool_policy.disabled_tools || []).join('\n')
  )
  const [toolApprovals, setToolApprovals] = useState(
    Object.entries(connector.tool_policy.tool_approval_modes || {}).map(([name, mode]) => ({
      id: crypto.randomUUID(),
      name,
      mode: mode as ToolApprovalMode,
    }))
  )
  const editing = selected === 'new' || selected === connector.connection_id
  useEffect(() => {
    const controller = new AbortController()
    setAccountsLoading(true)
    const query = new URLSearchParams({
      connector_id: connector.id,
      offset: String(accountOffset),
      limit: '50',
    })
    void userClient
      .get<PluginConnectionPage>(`${PLUGIN_ROOT}/connections?${query}`, {
        signal: controller.signal,
      })
      .then((page) => {
        if (controller.signal.aborted) return
        setAccounts((current) => (accountOffset ? [...current, ...page.items] : page.items))
        setNextOffset(page.next_offset)
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(message(cause))
      })
      .finally(() => {
        if (!controller.signal.aborted) setAccountsLoading(false)
      })
    return () => controller.abort()
  }, [connector.id, accountOffset])
  const [approvalMode, setApprovalMode] = useState<ToolApprovalMode>(connector.approval_mode)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const path = `${PLUGIN_ROOT}/installations/${encodeURIComponent(installationId)}/connectors/${encodeURIComponent(connector.id)}`
  async function save() {
    setBusy(true)
    setError('')
    try {
      let request: PluginConnectionRequest
      const expected = { expected_installation_generation: installationGeneration }
      if (!editing) {
        const account = accounts.find((item) => item.id === selected)
        if (!account) throw new Error('Reload saved accounts before selecting this connection.')
        request = {
          ...expected,
          action: 'bind',
          connection_id: account.id,
          expected_revision: account.revision,
        }
      } else {
        const names = (value: string) =>
          value
            .split('\n')
            .map((name) => name.trim())
            .filter(Boolean)
        const configuration = {
          ...expected,
          account_label: label,
          approval_mode: approvalMode,
          ...(token ? { access_token: token } : {}),
          config: {
            ...connector.config,
            ...(connector.config.transport === 'http'
              ? { url: destination }
              : { command: destination, args: JSON.parse(argumentsText) }),
          },
          tool_policy: {
            enabled_tools: allowAllTools ? null : names(allowedTools),
            disabled_tools: names(blockedTools),
            tool_approval_modes: Object.fromEntries(
              toolApprovals
                .filter((rule) => rule.name.trim())
                .map((rule) => [rule.name.trim(), rule.mode])
            ),
          },
        }
        if (selected === 'new') {
          request = { ...configuration, action: 'create' }
        } else {
          if (connector.connection_id === null || connector.revision === null)
            throw new Error('Reload this connection before changing its settings.')
          request = {
            ...configuration,
            action: 'update',
            connection_id: connector.connection_id,
            expected_revision: connector.revision,
          }
        }
      }
      await userClient.put(path, request)
      setToken('')
      onChange()
    } catch (cause) {
      setError(message(cause))
    } finally {
      setBusy(false)
    }
  }
  return (
    <fieldset className="space-y-3 rounded-lg border border-token-border p-3">
      <legend className="px-1 font-medium">{connector.id}</legend>
      <p className="break-all text-sm text-token-text-secondary">
        {connector.config.transport === 'http'
          ? connector.config.url
          : [connector.config.command, ...(connector.config.args || [])].join(' ')}
      </p>
      {connector.config.transport === 'stdio' && (
        <p className="text-sm">
          This connector runs the publisher’s command on this device when used.
        </p>
      )}
      <p className="text-sm">Status: {connector.status.replaceAll('_', ' ')}</p>
      {connector.next_action && (
        <p className="text-sm text-token-text-secondary">
          {
            {
              connect: 'Connect an account to use this connector.',
              refresh: 'Check the connection to discover its tools.',
              reconnect: 'Reconnect this account to restore access.',
              configure: 'Review this connection’s settings before connecting.',
              retry: 'The connection is unavailable. Try checking it again.',
              upgrade: 'This connector requires capabilities that this version cannot use.',
            }[connector.next_action]
          }
        </p>
      )}
      <label className="block space-y-1 text-sm">
        Account
        <select
          className={INPUT}
          value={selected}
          onChange={(event) => {
            setSelected(event.target.value)
            setToken('')
            if (event.target.value === 'new') {
              setLabel('')
              setApprovalMode('prompt')
            } else if (event.target.value === connector.connection_id) {
              setLabel(connector.account_label || '')
              setApprovalMode(connector.approval_mode)
            }
          }}
        >
          {connector.connection_id && (
            <option value={connector.connection_id}>
              {connector.account_label || 'Current account'} (current)
            </option>
          )}
          {accounts
            .filter(
              (account) =>
                account.id !== connector.connection_id &&
                account.enabled &&
                account.transport === connector.config.transport
            )
            .map((account) => (
              <option key={account.id} value={account.id}>
                {account.account_label || 'Unnamed account'} · {account.status}
              </option>
            ))}
          <option value="new">New account</option>
        </select>
      </label>
      {nextOffset !== null && (
        <Button
          type="button"
          disabled={accountsLoading}
          onClick={() => setAccountOffset(nextOffset)}
        >
          More saved accounts
        </Button>
      )}
      {!editing && (
        <p className="text-sm">
          This plugin will use the saved account’s credentials and approval settings.
        </p>
      )}
      {editing && (
        <>
          <label className="block space-y-1 text-sm">
            {connector.config.transport === 'http' ? 'Server URL' : 'Command'}
            <input
              className={INPUT}
              value={destination}
              onChange={(event) => setDestination(event.target.value)}
            />
          </label>
          {connector.config.transport === 'stdio' && (
            <label className="block space-y-1 text-sm">
              Arguments (JSON array)
              <input
                className={INPUT}
                value={argumentsText}
                onChange={(event) => setArgumentsText(event.target.value)}
              />
            </label>
          )}
          <label className="block space-y-1 text-sm">
            Account label
            <input
              className={INPUT}
              value={label}
              onChange={(event) => setLabel(event.target.value)}
            />
          </label>
          <label className="block space-y-1 text-sm">
            {selected !== 'new' && connector.has_credentials
              ? 'Replace access token (optional)'
              : 'Access token (optional)'}
            <input
              className={INPUT}
              type="password"
              autoComplete="off"
              value={token}
              onChange={(event) => setToken(event.target.value)}
            />
          </label>
          <label className="block space-y-1 text-sm">
            Tool approval
            <select
              className={INPUT}
              value={approvalMode}
              onChange={(event) => setApprovalMode(event.target.value as ToolApprovalMode)}
            >
              <option value="prompt">Ask every time</option>
              <option value="writes">Ask before changes</option>
              <option value="approve">Always allow</option>
            </select>
          </label>
          <details className="space-y-3 text-sm">
            <summary className="cursor-pointer">Tool access</summary>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={allowAllTools}
                onChange={(event) => setAllowAllTools(event.target.checked)}
              />
              Allow all tools
            </label>
            <label className="block space-y-1">
              Allowed tools (one name per line)
              <textarea
                className={INPUT}
                disabled={allowAllTools}
                value={allowedTools}
                onChange={(event) => setAllowedTools(event.target.value)}
              />
            </label>
            <label className="block space-y-1">
              Blocked tools (one name per line)
              <textarea
                className={INPUT}
                value={blockedTools}
                onChange={(event) => setBlockedTools(event.target.value)}
              />
            </label>
            <p>
              With “Allow all tools” off, an empty list blocks every tool. Blocked tools remain
              unavailable even when listed as allowed.
            </p>
            {toolApprovals.map((rule) => (
              <div key={rule.id} className="flex items-end gap-2">
                <label className="min-w-0 flex-1 space-y-1">
                  Tool name
                  <input
                    className={INPUT}
                    value={rule.name}
                    onChange={(event) =>
                      setToolApprovals((rules) =>
                        rules.map((item) =>
                          item.id === rule.id ? { ...item, name: event.target.value } : item
                        )
                      )
                    }
                  />
                </label>
                <label className="space-y-1">
                  Approval for this tool
                  <select
                    className={INPUT}
                    value={rule.mode}
                    onChange={(event) =>
                      setToolApprovals((rules) =>
                        rules.map((item) =>
                          item.id === rule.id
                            ? { ...item, mode: event.target.value as ToolApprovalMode }
                            : item
                        )
                      )
                    }
                  >
                    <option value="prompt">Ask every time</option>
                    <option value="writes">Ask before changes</option>
                    <option value="approve">Always allow</option>
                  </select>
                </label>
                <Button
                  type="button"
                  onClick={() =>
                    setToolApprovals((rules) => rules.filter((item) => item.id !== rule.id))
                  }
                >
                  Remove rule
                </Button>
              </div>
            ))}
            <Button
              type="button"
              onClick={() =>
                setToolApprovals((rules) => [
                  ...rules,
                  { id: crypto.randomUUID(), name: '', mode: 'prompt' },
                ])
              }
            >
              Add tool approval
            </Button>
          </details>
          {selected !== 'new' && (
            <p className="text-sm text-token-text-secondary">
              Changes to this account apply to every plugin using it.
            </p>
          )}
        </>
      )}
      {error && (
        <p role="alert" className="text-sm">
          {error}
        </p>
      )}
      <Button type="button" disabled={busy} onClick={() => void save()}>
        {busy ? 'Saving…' : 'Save connection'}
      </Button>
      {connector.connection_id && (
        <Button
          type="button"
          disabled={busy}
          onClick={() => {
            setBusy(true)
            void userClient
              .delete(
                `${PLUGIN_ROOT}/connections/${encodeURIComponent(connector.connection_id || '')}?expected_revision=${connector.revision}`
              )
              .then(onChange)
              .catch((cause) => setError(message(cause)))
              .finally(() => setBusy(false))
          }}
        >
          Disconnect
        </Button>
      )}
    </fieldset>
  )
}

export function GenericPluginActions({
  plugin,
  compact,
  onTry,
  onChanged,
}: { plugin: PlatformPlugin; compact?: boolean; onTry: () => void; onChanged?: () => void }) {
  const [current, setCurrent] = useState(plugin)
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const path = `${PLUGIN_ROOT}/installations/${encodeURIComponent(plugin.id)}`
  async function reload(notify = false) {
    const value = await userClient.get<PlatformPlugin>(path)
    setCurrent(value)
    if (notify) onChanged?.()
  }
  async function perform(action: () => Promise<unknown>) {
    setBusy(true)
    setError('')
    try {
      await action()
      await reload(true)
    } catch (cause) {
      setError(message(cause))
    } finally {
      setBusy(false)
    }
  }
  return (
    <div
      onClick={(event) => event.stopPropagation()}
      onKeyDown={(event) => event.stopPropagation()}
      className="flex items-center gap-2"
    >
      <Button
        type="button"
        onClick={() => {
          setOpen(true)
          void reload().catch((cause) => setError(message(cause)))
        }}
        aria-label={`Manage ${plugin.name}`}
      >
        Manage
      </Button>
      {!compact && (
        <Button
          type="button"
          disabled={!current.enabled || current.status !== 'ready'}
          onClick={onTry}
        >
          Try now
        </Button>
      )}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent className="max-h-[85vh] overflow-y-auto">
          <DialogTitle>{current.name}</DialogTitle>
          <DialogDescription>
            Manage this installation and its connections. Tool calls ask for approval by default.
          </DialogDescription>
          <p className="text-sm">
            Version {current.version} · {current.status}
          </p>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              checked={current.enabled}
              disabled={busy}
              onChange={(event) =>
                void perform(() =>
                  userClient.patch(path, {
                    enabled: event.target.checked,
                    expected_generation: current.generation,
                  })
                )
              }
            />
            Enable plugin
          </label>
          {current.generation !== null &&
            current.connectors.map((connector) => (
              <ConnectorEditor
                key={`${connector.id}:${connector.connection_id || ''}:${connector.revision || ''}`}
                connector={connector}
                installationId={current.id}
                installationGeneration={current.generation as number}
                onChange={() => void reload(true).catch((cause) => setError(message(cause)))}
              />
            ))}
          {error && (
            <p role="alert" className="text-sm">
              {error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              disabled={busy || !current.enabled}
              onClick={() => void perform(() => userClient.post(`${path}/refresh`))}
            >
              Check connections
            </Button>
            <Button
              type="button"
              disabled={busy}
              onClick={() =>
                void perform(() =>
                  userClient.post(`${path}/rollback`, {
                    expected_generation: current.generation,
                  })
                )
              }
            >
              Restore previous version
            </Button>
            <Button
              type="button"
              disabled={busy}
              onClick={() => {
                setBusy(true)
                void userClient
                  .delete(`${path}?expected_generation=${current.generation}`)
                  .then(() => {
                    setOpen(false)
                    onChanged?.()
                    window.dispatchEvent(new Event('plugins:changed'))
                  })
                  .catch((cause) => setError(message(cause)))
                  .finally(() => setBusy(false))
              }}
            >
              Uninstall
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  )
}
