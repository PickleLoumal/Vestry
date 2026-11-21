import { userClient } from '@/lib/userClient'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { GenericPluginActions } from './GenericPluginActions'
import { PluginsPage } from './index'
import type { PlatformPlugin, SavedPluginConnection } from './platformApi'

vi.mock('@/contexts/UserAuthContext', () => ({
  useUserAuth: () => ({ status: 'authed', me: { id: 'owner' } }),
}))
vi.mock('@/lib/userClient', () => ({
  userClient: { get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}))
vi.mock('./GmailPluginActions', () => ({ GmailPluginActions: () => null }))
vi.mock('./MessagesPluginActions', () => ({ MessagesPluginActions: () => null }))

const policy = { enabled_tools: null, disabled_tools: [], tool_approval_modes: {} }
const plugin: PlatformPlugin = {
  id: 'installed-records',
  generation: 1,
  publisher: null,
  package_id: 'example.records',
  name: 'Records',
  description: 'Find records',
  overview: 'Find records',
  version: '1',
  enabled: true,
  builtin: false,
  status: 'needs_connection',
  skills: [],
  connectors: [
    {
      id: 'records',
      config: {
        id: 'records',
        transport: 'http',
        url: 'https://example.test/mcp',
        args: [],
        env: {},
        env_refs: {},
        startup_timeout_seconds: 10,
        call_timeout_seconds: 60,
      },
      connection_id: null,
      revision: null,
      status: 'not_connected',
      error_code: null,
      next_action: 'connect',
      account_label: '',
      has_credentials: false,
      approval_mode: 'prompt',
      tool_policy: policy,
    },
  ],
}

function Location() {
  return <output data-testid="location">{useLocation().pathname}</output>
}
function renderPage() {
  return render(
    <MemoryRouter initialEntries={['/plugins']}>
      <Location />
      <Routes>
        <Route path="/plugins" element={<PluginsPage />} />
      </Routes>
    </MemoryRouter>
  )
}

beforeEach(() => vi.clearAllMocks())

describe('installed plugin directory', () => {
  it('renders a bounded page from a thousand installations and loads the next page', async () => {
    vi.mocked(userClient.get).mockImplementation(async (url) => {
      const offset = Number(new URL(url, 'http://test').searchParams.get('offset'))
      return {
        items: Array.from({ length: 50 }, (_, index) => ({
          ...plugin,
          id: `record-${offset + index}`,
          name: `Records ${offset + index}`,
        })),
        total: 1000,
        next_offset: offset + 50,
        local_execution_allowed: false,
      } as never
    })
    const { container } = renderPage()
    fireEvent.click(screen.getByRole('button', { name: /Personal/ }))
    await screen.findByText('Records 0')
    expect(container.querySelectorAll('[data-plugin-card]')).toHaveLength(50)
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('Records 50')
    expect(screen.queryByText('Records 0')).not.toBeInTheDocument()
    expect(container.querySelectorAll('[data-plugin-card]')).toHaveLength(50)
  })

  it('installs a manifest and manages its connection without navigating the card', async () => {
    vi.mocked(userClient.get).mockImplementation(
      async (url) =>
        (url.includes('/catalog')
          ? { items: [plugin], total: 1, next_offset: null, local_execution_allowed: false }
          : url.includes('/connections?')
            ? { items: [], total: 0, next_offset: null }
            : plugin) as never
    )
    vi.mocked(userClient.post).mockResolvedValue(plugin)
    vi.mocked(userClient.put).mockResolvedValue(plugin)
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Install plugin' }))
    const manifest = {
      package_id: 'example.records',
      name: 'Records',
      version: '1',
      connectors: [],
    }
    fireEvent.change(screen.getByLabelText('Plugin manifest'), {
      target: { value: JSON.stringify(manifest) },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Install', exact: true }))
    await waitFor(() =>
      expect(userClient.post).toHaveBeenCalledWith('/plugins/installations', { manifest })
    )
    fireEvent.click(await screen.findByRole('button', { name: 'Manage Records' }))
    fireEvent.change(await screen.findByLabelText('Access token (optional)'), {
      target: { value: 'synthetic-token' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
    await waitFor(() =>
      expect(userClient.put).toHaveBeenCalledWith(
        '/plugins/installations/installed-records/connectors/records',
        {
          account_label: '',
          approval_mode: 'prompt',
          access_token: 'synthetic-token',
          action: 'create',
          expected_installation_generation: 1,
          config: plugin.connectors[0].config,
          tool_policy: policy,
        }
      )
    )
    expect(screen.getByTestId('location')).toHaveTextContent('/plugins')
    expect(screen.getByRole('dialog')).toBeInTheDocument()
  })
})

const connected: PlatformPlugin = {
  ...plugin,
  generation: 2,
  status: 'configured',
  connectors: [
    {
      ...plugin.connectors[0],
      connection_id: 'work-id',
      revision: 4,
      account_label: 'Work',
      status: 'configured',
      next_action: 'refresh',
      has_credentials: true,
      config: {
        ...plugin.connectors[0].config,
        url: 'https://custom.test/work',
        call_timeout_seconds: 120,
      },
    },
  ],
}
const endpoint = '/plugins/installations/installed-records/connectors/records'

function mockAccountPage(current: PlatformPlugin, accounts: SavedPluginConnection[] = []) {
  vi.mocked(userClient.get).mockImplementation(
    async (url) =>
      (url.includes('/connections?')
        ? { items: accounts, total: accounts.length, next_offset: null }
        : current) as never
  )
  vi.mocked(userClient.put).mockResolvedValue(current)
}
async function manage(current: PlatformPlugin) {
  render(<GenericPluginActions plugin={current} onTry={() => {}} />)
  fireEvent.click(screen.getByRole('button', { name: 'Manage Records' }))
  await screen.findByLabelText('Account')
}

it('binds a saved account using both observed revisions', async () => {
  mockAccountPage(connected, [
    {
      id: 'home-id',
      revision: 7,
      connector_id: 'records',
      account_label: 'Home',
      transport: 'http',
      status: 'ready',
      enabled: true,
      approval_mode: 'prompt',
      error_code: null,
      next_action: null,
      tool_policy: policy,
    },
  ])
  await manage(connected)
  await screen.findByRole('option', { name: 'Home · ready' })
  fireEvent.change(screen.getByLabelText('Account'), { target: { value: 'home-id' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenCalledWith(endpoint, {
      action: 'bind',
      connection_id: 'home-id',
      expected_revision: 7,
      expected_installation_generation: 2,
    })
  )
})

it('creates a new account from the visible custom configuration instead of the manifest', async () => {
  mockAccountPage(connected)
  await manage(connected)
  expect(screen.getByLabelText('Server URL')).toHaveValue('https://custom.test/work')
  fireEvent.change(screen.getByLabelText('Server URL'), {
    target: { value: 'https://custom.test/personal' },
  })
  fireEvent.change(screen.getByLabelText('Account'), { target: { value: 'new' } })
  fireEvent.change(screen.getByLabelText('Account label'), { target: { value: 'Personal' } })
  fireEvent.change(screen.getByLabelText('Access token (optional)'), {
    target: { value: 'personal-token' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenCalledWith(endpoint, {
      action: 'create',
      expected_installation_generation: 2,
      config: { ...connected.connectors[0].config, url: 'https://custom.test/personal' },
      account_label: 'Personal',
      approval_mode: 'prompt',
      access_token: 'personal-token',
      tool_policy: policy,
    })
  )
})

it('preserves stdio arguments and environment when creating another account', async () => {
  const local: PlatformPlugin = {
    ...connected,
    connectors: [
      {
        ...connected.connectors[0],
        config: {
          id: 'records',
          transport: 'stdio',
          command: 'node',
          args: ['server.mjs', '--workspace', '/work'],
          env: { MODE: 'local' },
          env_refs: { API_TOKEN: 'PERSONAL_API_TOKEN' },
          startup_timeout_seconds: 20,
          call_timeout_seconds: 90,
        },
      },
    ],
  }
  mockAccountPage(local)
  await manage(local)
  fireEvent.change(screen.getByLabelText('Arguments (JSON array)'), {
    target: { value: '["server.mjs","--workspace","/personal"]' },
  })
  fireEvent.change(screen.getByLabelText('Account'), { target: { value: 'new' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenCalledWith(endpoint, {
      action: 'create',
      expected_installation_generation: 2,
      config: { ...local.connectors[0].config, args: ['server.mjs', '--workspace', '/personal'] },
      account_label: '',
      approval_mode: 'prompt',
      tool_policy: policy,
    })
  )
})

it('saves tool restrictions and per-tool approval with the current connection revision', async () => {
  mockAccountPage(connected)
  await manage(connected)
  fireEvent.click(screen.getByText('Tool access'))
  fireEvent.click(screen.getByLabelText('Allow all tools'))
  fireEvent.change(screen.getByLabelText('Allowed tools (one name per line)'), {
    target: { value: 'search\n delete\n' },
  })
  fireEvent.change(screen.getByLabelText('Blocked tools (one name per line)'), {
    target: { value: 'delete' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Add tool approval' }))
  fireEvent.change(screen.getByLabelText('Tool name'), { target: { value: 'search' } })
  fireEvent.change(screen.getByLabelText('Approval for this tool'), {
    target: { value: 'approve' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenCalledWith(endpoint, {
      action: 'update',
      connection_id: 'work-id',
      expected_revision: 4,
      expected_installation_generation: 2,
      config: connected.connectors[0].config,
      account_label: 'Work',
      approval_mode: 'prompt',
      tool_policy: {
        enabled_tools: ['search', 'delete'],
        disabled_tools: ['delete'],
        tool_approval_modes: { search: 'approve' },
      },
    })
  )
})

it('shows recovery guidance for an unavailable connection', async () => {
  const failed: PlatformPlugin = {
    ...connected,
    status: 'error',
    connectors: [
      {
        ...connected.connectors[0],
        status: 'error',
        error_code: 'plugin_credentials_unavailable',
        next_action: 'reconnect',
      },
    ],
  }
  mockAccountPage(failed)
  await manage(failed)
  expect(screen.getByText('Status: error')).toBeInTheDocument()
  expect(screen.getByText('Reconnect this account to restore access.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Try now', hidden: true })).toBeDisabled()
})

it('keeps a deny-all policy when saving unrelated account settings', async () => {
  const restricted: PlatformPlugin = {
    ...connected,
    connectors: [{ ...connected.connectors[0], tool_policy: { ...policy, enabled_tools: [] } }],
  }
  mockAccountPage(restricted)
  await manage(restricted)
  fireEvent.click(screen.getByText('Tool access'))
  expect(screen.getByLabelText('Allow all tools')).not.toBeChecked()
  fireEvent.change(screen.getByLabelText('Account label'), { target: { value: 'Restricted' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenCalledWith(
      endpoint,
      expect.objectContaining({
        account_label: 'Restricted',
        tool_policy: { ...policy, enabled_tools: [] },
      })
    )
  )
})

it('uses the refreshed revision for subsequent edits', async () => {
  let current = connected
  vi.mocked(userClient.get).mockImplementation(
    async (url) =>
      (url.includes('/connections?')
        ? { items: [], total: 0, next_offset: null }
        : current) as never
  )
  vi.mocked(userClient.put).mockImplementation(async () => {
    current = {
      ...current,
      generation: 3,
      connectors: [{ ...current.connectors[0], revision: 5, account_label: 'Updated' }],
    }
    return current as never
  })
  await manage(connected)
  fireEvent.change(screen.getByLabelText('Account label'), { target: { value: 'Updated' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await screen.findByRole('option', { name: 'Updated (current)' })
  fireEvent.click(screen.getByRole('button', { name: 'Save connection' }))
  await waitFor(() =>
    expect(userClient.put).toHaveBeenLastCalledWith(
      endpoint,
      expect.objectContaining({
        action: 'update',
        expected_revision: 5,
        expected_installation_generation: 3,
      })
    )
  )
})

it('guards installation changes and disconnect with their observed versions', async () => {
  mockAccountPage(connected)
  vi.mocked(userClient.patch).mockResolvedValue(connected)
  vi.mocked(userClient.post).mockResolvedValue(connected)
  vi.mocked(userClient.delete).mockResolvedValue(undefined)
  await manage(connected)
  fireEvent.click(screen.getByLabelText('Enable plugin'))
  await waitFor(() =>
    expect(userClient.patch).toHaveBeenCalledWith('/plugins/installations/installed-records', {
      enabled: false,
      expected_generation: 2,
    })
  )
  await waitFor(() =>
    expect(screen.getByRole('button', { name: 'Restore previous version' })).not.toBeDisabled()
  )
  fireEvent.click(screen.getByRole('button', { name: 'Restore previous version' }))
  await waitFor(() =>
    expect(userClient.post).toHaveBeenCalledWith(
      '/plugins/installations/installed-records/rollback',
      { expected_generation: 2 }
    )
  )
  fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }))
  await waitFor(() =>
    expect(userClient.delete).toHaveBeenCalledWith(
      '/plugins/connections/work-id?expected_revision=4'
    )
  )
  await waitFor(() => expect(screen.getByRole('button', { name: 'Uninstall' })).not.toBeDisabled())
  fireEvent.click(screen.getByRole('button', { name: 'Uninstall' }))
  await waitFor(() =>
    expect(userClient.delete).toHaveBeenCalledWith(
      '/plugins/installations/installed-records?expected_generation=2'
    )
  )
})
