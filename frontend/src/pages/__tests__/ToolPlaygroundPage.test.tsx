import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import {
  ToolPlaygroundPage,
  buildDefaultArguments,
  missingRequiredArguments,
} from '../ToolPlaygroundPage'

const apiMocks = vi.hoisted(() => ({
  apiErrorClass: class ApiError extends Error {
    status: number

    constructor(status: number, message: string) {
      super(message)
      this.status = status
    }
  },
  customFetch: vi.fn(),
  wire: {
    apiError: 'ApiError',
    baseCurrency: 'base_currency',
    inputSchema: 'input_schema',
    toolName: 'tool_name',
  } as const,
}))

vi.mock('@/shared/api', () => ({
  [apiMocks.wire.apiError]: apiMocks.apiErrorClass,
  customFetch: apiMocks.customFetch,
}))

const { wire } = apiMocks

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <ToolPlaygroundPage />
    </QueryClientProvider>
  )
}

const catalogResponse = JSON.parse(`{
  "items": [
    {
      "name": "market_fx_rates",
      "aliases": [],
      "description": "Resolve FX rates.",
      "input_schema": {
        "type": "object",
        "properties": {
          "base_currency": {
            "type": "string",
            "default": "HKD",
            "description": "Base currency."
          }
        },
        "required": ["base_currency"],
        "additionalProperties": false
      },
      "group": "market",
      "user_facing_name": "Market Fx Rates",
      "capability_kind": "search",
      "interaction_kind": "none",
      "activity_surface": "work",
      "result_surface": "work",
      "collapse_kind": "default",
      "result_kind": "text",
      "is_native": false,
      "is_read_only": true,
      "is_destructive": false,
      "requires_user_interaction": false,
      "tool_ref": "market_fx_rates@1",
      "namespace": "vestry",
      "contract_version": "1",
      "schema_digest": "market-fx-schema-digest",
      "exposure": "searchable",
      "readiness": "ready",
      "is_executable": true,
      "disabled_reason": null,
      "result_metadata": {
        "output_schema": null,
        "persist_above_chars": 12000,
        "never_persist": false,
        "reference_kind": "json_ref",
        "fetch_tool_name": "tool_result_fetch",
        "emits_evidence": true,
        "evidence_source_override": "web",
        "default_summary": "FX rates"
      }
    },
    {
      "name": "propose_transaction",
      "aliases": [],
      "description": "Create a transaction proposal.",
      "input_schema": { "type": "object", "properties": {} },
      "group": "proposal",
      "user_facing_name": "Propose Transaction",
      "capability_kind": "action",
      "interaction_kind": "proposal",
      "activity_surface": "work",
      "result_surface": "answer_body",
      "collapse_kind": "default",
      "result_kind": "approval",
      "is_native": false,
      "is_read_only": false,
      "is_destructive": false,
      "requires_user_interaction": false,
      "tool_ref": "propose_transaction@1",
      "namespace": "vestry",
      "contract_version": "1",
      "schema_digest": "propose-transaction-schema-digest",
      "exposure": "direct",
      "readiness": "ready",
      "is_executable": false,
      "disabled_reason": "Approval/proposal tools must run through the proposal UI.",
      "result_metadata": {
        "output_schema": null,
        "persist_above_chars": 12000,
        "never_persist": false,
        "reference_kind": "json_ref",
        "fetch_tool_name": "tool_result_fetch",
        "emits_evidence": false,
        "evidence_source_override": null,
        "default_summary": ""
      }
    }
  ]
}`) as { items: Record<string, unknown>[] }

describe('ToolPlaygroundPage helpers', () => {
  it('builds default arguments and detects missing required values', () => {
    const schema = catalogResponse.items[0][wire.inputSchema] as Parameters<
      typeof buildDefaultArguments
    >[0]

    expect(buildDefaultArguments(schema)).toEqual({ [wire.baseCurrency]: 'HKD' })
    expect(missingRequiredArguments(schema, {})).toEqual(['base_currency'])
    expect(missingRequiredArguments(schema, { [wire.baseCurrency]: 'HKD' })).toEqual([])
  })
})

describe('ToolPlaygroundPage', () => {
  it('renders catalog filters and executes read-only tools', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/tools/catalog') {
        return Promise.resolve(catalogResponse)
      }
      if (url === '/agents/tools/execute') {
        return Promise.resolve(
          JSON.parse(`{
            "tool_name": "market_fx_rates",
            "run_id": "run-fx-1",
            "call_id": "call-fx-1",
            "status": "success",
            "duration_ms": 12,
            "summary": "FX rates loaded",
            "output": {
              "summary": "FX rates loaded",
              "base_currency": "USD"
            },
            "display": {
              "user_facing_name": "Market Fx Rates"
            },
            "proof": {
              "status": "available",
              "attempts": 1,
              "last_error_type": null
            },
            "attribution_token": "signed-run-fx-1",
            "evidence": [
              {
                "handle": {
                  "alias": "e_0123456789abcdef0123",
                  "evidence_id": "fx_1",
                  "display_value": "7.8 HKD per USD"
                },
                "item": {
                  "evidence_id": "fx_1",
                  "origin_run_id": "run-fx-1",
                  "origin_call_id": "call-fx-1",
                  "tool_name": "market_fx_rates",
                  "source": "web",
                  "kind": "metric",
                  "label": "USD/HKD rate",
                  "display_value": "7.8 HKD per USD"
                }
              }
            ]
          }`)
        )
      }
      return Promise.reject(new Error(`Unexpected URL ${url}`))
    })

    renderPage()

    expect((await screen.findAllByText('market_fx_rates')).length).toBeGreaterThan(0)
    expect(screen.getByText('propose_transaction')).toBeInTheDocument()

    fireEvent.change(screen.getByLabelText('Filter by tool state'), {
      target: { value: 'searchable' },
    })
    expect(screen.queryByText('propose_transaction')).not.toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Filter by tool state'), {
      target: { value: 'all' },
    })

    const selectedToolRow = screen.getByRole('button', {
      name: 'market_fx_rates Market Fx Rates',
    })
    const unselectedToolRow = screen.getByRole('button', {
      name: 'propose_transaction Propose Transaction',
    })
    expect(selectedToolRow).toHaveAttribute('aria-current', 'true')
    expect(selectedToolRow.querySelector('[data-tool-status-marker]')).toHaveClass('bg-emerald-500')
    expect(unselectedToolRow).toHaveClass('hover:bg-muted/80')
    expect(unselectedToolRow).not.toHaveClass('hover:bg-[#504B04]/[0.05]')
    expect(unselectedToolRow.querySelector('[data-tool-status-marker]')).toHaveClass('bg-surface-strong')

    fireEvent.click(screen.getByRole('tab', { name: 'Result' }))
    expect(screen.getByText('Emits evidence')).toBeInTheDocument()
    expect(screen.getByText('web')).toBeInTheDocument()

    fireEvent.change(screen.getByDisplayValue('HKD'), {
      target: { value: 'USD' },
    })
    fireEvent.click(screen.getByRole('button', { name: /^Run$/ }))

    await screen.findByText('FX rates loaded')
    expect(screen.getByText('run run-fx-1 · call call-fx-1')).toBeInTheDocument()
    expect(screen.getByText('Evidence')).toBeInTheDocument()
    expect(screen.getByText('proof available')).toBeInTheDocument()
    expect(screen.getByText(/"alias": "e_0123456789abcdef0123"/)).toBeInTheDocument()
    expect(screen.getByText(/"origin_call_id": "call-fx-1"/)).toBeInTheDocument()
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/tools/execute', {
      method: 'POST',
      body: {
        [wire.toolName]: 'market_fx_rates',
        arguments: { [wire.baseCurrency]: 'USD' },
      },
    })

    fireEvent.click(screen.getByRole('button', { name: /^Run$/ }))
    await waitFor(() => {
      const executionCalls = apiMocks.customFetch.mock.calls.filter(
        ([url]) => url === '/agents/tools/execute'
      )
      expect(executionCalls).toHaveLength(2)
      expect(executionCalls[1]?.[1]).toEqual({
        method: 'POST',
        body: {
          [wire.toolName]: 'market_fx_rates',
          arguments: { [wire.baseCurrency]: 'USD' },
          attribution_token: 'signed-run-fx-1',
        },
      })
    })
  })

  it('runs the selected executable tool with the workspace keyboard shortcut', async () => {
    apiMocks.customFetch.mockImplementation((url: string) => {
      if (url === '/agents/tools/catalog') return Promise.resolve(catalogResponse)
      if (url === '/agents/tools/execute') {
        return Promise.resolve(
          JSON.parse(`{
            "tool_name": "market_fx_rates",
            "run_id": "run-fx-2",
            "call_id": "call-fx-2",
            "status": "success",
            "duration_ms": 8,
            "summary": "Shortcut run complete",
            "output": { "ok": true },
            "display": null,
            "proof": {
              "status": "not_required",
              "attempts": 0,
              "last_error_type": null
            },
            "attribution_token": "signed-run-fx-2",
            "evidence": []
          }`)
        )
      }
      return Promise.reject(new Error(`Unexpected URL ${url}`))
    })

    renderPage()
    await screen.findByDisplayValue('HKD')

    fireEvent.keyDown(screen.getByRole('main'), { key: 'Enter', ctrlKey: true })

    await screen.findByText('Shortcut run complete')
    expect(apiMocks.customFetch).toHaveBeenCalledWith('/agents/tools/execute', {
      method: 'POST',
      body: {
        [wire.toolName]: 'market_fx_rates',
        arguments: { [wire.baseCurrency]: 'HKD' },
      },
    })
  })

  it('shows disabled reasons for documentation-only tools', async () => {
    apiMocks.customFetch.mockResolvedValue(catalogResponse)
    renderPage()

    fireEvent.click(await screen.findByText('propose_transaction'))

    await waitFor(() => {
      expect(screen.getByText('docs only')).toBeInTheDocument()
    })
    expect(
      screen.getByText('Approval/proposal tools must run through the proposal UI.')
    ).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /^Run$/ })).toBeDisabled()
  })
})
