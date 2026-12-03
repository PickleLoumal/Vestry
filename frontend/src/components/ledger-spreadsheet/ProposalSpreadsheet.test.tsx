import type { ProposalCardProps } from '@/components/tool-permission/ToolPermissionCard/types'
import type { ProposalGroupView } from '@/components/tool-permission/proposals/types'
import { Toaster } from '@/components/ui/sonner'
import { ChatCsvPreviewProvider as ChatCsvPreview, ChatSourceAttachment } from '@/pages/ChatPage/ChatCsvPreview'
import { proposalSource } from '@/pages/ChatPage/chatWorkspaceFiles'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import type { IWorkbookData } from '@univerjs/presets'
import { useState, type ComponentProps } from 'react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import ReplySpreadsheet from './ProposalSpreadsheet'

function ChatCsvPreviewProvider(props: ComponentProps<typeof ChatCsvPreview>) {
  const [client] = useState(() => new QueryClient({ defaultOptions: { queries: { retry: false } } }))
  return <QueryClientProvider client={client}><ChatCsvPreview {...props} /></QueryClientProvider>
}

function ProposalSpreadsheet(props: ProposalCardProps) {
  return <ReplySpreadsheet {...proposalSource(props.messageId, [props])!} />
}
import { proposalSheets, proposalWorkbook } from './model'
import { flushLedgerEditor } from './pendingEdits'

const mocks = vi.hoisted(() => ({
  read: vi.fn(),
  mount: vi.fn(),
  dispose: vi.fn(),
  accounts: vi.fn(),
  fetch: vi.fn(),
  blob: vi.fn(),
  toast: vi.fn(),
  dismiss: vi.fn(),
}))
vi.mock('sonner', async () => {
  const actual = await vi.importActual<typeof import('sonner')>('sonner')
  mocks.toast.mockImplementation(actual.toast.error)
  mocks.dismiss.mockImplementation(actual.toast.dismiss)
  return { ...actual, toast: { error: mocks.toast, dismiss: mocks.dismiss } }
})
vi.mock('@/components/transactions/api', () => ({
  useTransactionAccounts: mocks.accounts,
}))
vi.mock('@/shared/api', () => ({
  useListCategoriesCategoriesGet: () => ({ isPending: false, data: { items: [] } }),
}))
vi.mock('@/shared/api/fetcher', () => ({ customFetch: mocks.fetch, customFetchBlob: mocks.blob }))
vi.mock('./LedgerWorkbook', async () => {
  const { useEffect } = await import('react')
  return {
    default: ({
      onReady,
      editable,
      onChange,
    }: {
      onReady: (handle: unknown) => void
      editable: boolean
      onChange?: () => void
    }) => {
      useEffect(() => {
        mocks.mount()
        return () => { mocks.dispose() }
      }, [])
      useEffect(() => {
        onReady({ read: mocks.read, setEditable: vi.fn() })
        return () => onReady(null)
      }, [onReady])
      return (
        <div data-testid="proposal-workbook" data-editable={editable}>
          Workbook test boundary
          <button type="button" onClick={onChange}>
            Edit cell
          </button>
        </div>
      )
    },
  }
})

function fixture(): ProposalGroupView {
  return {
    group_id: 'save-test',
    kind: 'transaction',
    status: 'pending',
    title: 'Review',
    summary: '',
    version: 1,
    items: ['a', 'b'].map((id, index) => ({
      item_id: id,
      display_order: index,
      action_type: 'create_transaction',
      status: 'pending',
      execution_result: null,
      current_revision: {
        revision_id: id,
        summary: '',
        details: {},
        impact_snapshot: {},
        status: 'pending',
        payload: { amount: '1', description: id },
      },
    })),
  }
}
let remote: ProposalGroupView
let workbook: IWorkbookData
beforeEach(() => {
  vi.stubGlobal(
    'matchMedia',
    vi.fn().mockImplementation((media: string) => ({
      media,
      matches: false,
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }))
  )
  vi.clearAllMocks()
  mocks.accounts.mockReturnValue({
    isPending: false,
    data: { source_accounts: [], destination_accounts: [] },
  })
  remote = fixture()
  workbook = proposalWorkbook(remote, proposalSheets([remote]), {}) as IWorkbookData
  workbook.sheets.create_transaction.cellData[1][2] = { v: 10 }
  workbook.sheets.create_transaction.cellData[2][2] = { v: 20 }
  mocks.read.mockImplementation(async () => workbook)
  mocks.fetch.mockImplementation(async () => ({ proposal_group: structuredClone(remote) }))
})
afterEach(() => {
  mocks.dismiss()
  cleanup()
  vi.unstubAllGlobals()
})

describe('spreadsheet confirmation handoff', () => {
  it('edits one combined workbook using each group version and retries only unsaved rows', async () => {
    const first = fixture()
    const second = fixture()
    second.group_id = 'second'
    second.version = 7
    second.items.forEach((item) => {
      item.item_id = `second-${item.item_id}`
    })
    const groups = new Map([first, second].map((group) => [group.group_id, group]))
    const sheets = proposalSheets([first, second])
    workbook = proposalWorkbook(
      { group_id: 'reply:1', title: 'Review' },
      sheets,
      {}
    ) as IWorkbookData
    for (let row = 1; row <= 4; row++)
      workbook.sheets.create_transaction.cellData[row][2] = { v: row * 10 }
    mocks.fetch.mockImplementation(async (endpoint: string) => ({
      proposal_group: structuredClone(groups.get(endpoint.split('/').at(-1)!)),
    }))
    let failSecond = true
    const edit = vi.fn(
      async (
        _message: number,
        groupId: string,
        itemId: string,
        version: number,
        patch: Record<string, unknown>
      ) => {
        if (groupId === 'second' && failSecond) throw new Error('Second group unavailable')
        const group = groups.get(groupId)!
        expect(version).toBe(group.version)
        const item = group.items.find((item) => item.item_id === itemId)!
        item.current_revision = {
          ...item.current_revision,
          revision_id: `${itemId}-${++group.version}`,
          payload: { ...item.current_revision.payload, ...patch },
        }
        return structuredClone(group)
      }
    )
    const source = proposalSource(
      1,
      [first, second].map((proposalGroup) => ({
        proposalGroup: structuredClone(proposalGroup),
        messageId: 1,
        canAct: true,
        onEditProposalGroupItem: edit,
      }))
    )!
    render(<ReplySpreadsheet {...source} />)
    expect(screen.getAllByTestId('proposal-workbook')).toHaveLength(1)
    await act(async () => {
      await expect(flushLedgerEditor('second', 7)).rejects.toThrow('Second group unavailable')
    })
    failSecond = false
    await act(async () => {
      expect(await flushLedgerEditor('second', 7)).toBe(9)
      expect(await flushLedgerEditor('save-test', 1)).toBe(3)
    })
    expect(edit.mock.calls.map((call) => call.slice(1, 4))).toEqual([
      ['save-test', 'a', 1],
      ['save-test', 'b', 2],
      ['second', 'second-a', 7],
      ['second', 'second-a', 7],
      ['second', 'second-b', 8],
    ])
  })

  it('exports all latest groups from one reply file and keeps approved rows read-only', async () => {
    const first = fixture()
    const second = fixture()
    second.group_id = 'second'
    second.items.forEach((item) => {
      item.item_id = `second-${item.item_id}`
    })
    const groups = [first, second].map((group) => ({
      ...group,
      status: 'approved' as const,
      items: group.items.map((item) => ({ ...item, status: 'approved' as const })),
    }))
    mocks.fetch.mockImplementation(async (endpoint: string) => ({
      proposal_group: groups.find((group) => endpoint.endsWith(group.group_id)),
    }))
    const source = proposalSource(
      1,
      groups.map((proposalGroup) => ({ proposalGroup, messageId: 1, canAct: true }))
    )!
    render(
      <ChatCsvPreviewProvider sessionId="combined-export" files={[source]}>
        <ChatSourceAttachment file={source} />
      </ChatCsvPreviewProvider>,
      { wrapper: MemoryRouter }
    )
    fireEvent.click(screen.getByRole('button', { name: 'Open Review.csv' }))
    expect(await screen.findByTestId('proposal-workbook')).toHaveAttribute('data-editable', 'false')
    fireEvent.click(screen.getByRole('button', { name: 'View source' }))
    await waitFor(() =>
      expect(document.querySelector('.cw-raw')).toHaveTextContent('second-b,create_transaction')
    )
    expect(document.querySelector('.cw-raw')).toHaveTextContent('a,create_transaction')
    expect(screen.getAllByTestId('proposal-workbook')).toHaveLength(1)
    expect(mocks.fetch).toHaveBeenCalledWith('/agents/proposal-groups/save-test')
    expect(mocks.fetch).toHaveBeenCalledWith('/agents/proposal-groups/second')
  })

  it('renders an autosave failure through the real Sonner host until resolved', async () => {
    render(
      <>
        <Toaster />
        <ProposalSpreadsheet
          proposalGroup={fixture()}
          messageId={1}
          canAct
          onEditProposalGroupItem={vi.fn().mockRejectedValue(new Error('Autosave failed'))}
        />
      </>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Edit cell' }))
    expect(await screen.findByText('Autosave failed', {}, { timeout: 2500 })).toBeInTheDocument()
    expect(mocks.toast).toHaveBeenCalledWith(
      'Autosave failed',
      expect.objectContaining({ duration: Number.POSITIVE_INFINITY })
    )
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Discard' })).toBeInTheDocument()
  })

  it('reports the first edit against a terminal proposal without closing the workbook', async () => {
    const group = fixture()
    group.status = 'rejected'
    group.items.forEach((item) => {
      item.status = 'rejected'
    })
    render(
      <>
        <Toaster />
        <ProposalSpreadsheet
          proposalGroup={group}
          messageId={1}
          canAct
          onEditProposalGroupItem={vi.fn()}
        />
      </>
    )
    // A value-change event can already be queued when the proposal becomes read-only.
    fireEvent.click(screen.getByRole('button', { name: 'Edit cell' }))
    expect(
      await screen.findByText('Only pending proposal rows can be edited.', {}, { timeout: 2200 })
    ).toBeInTheDocument()
    expect(mocks.read).toHaveBeenCalledTimes(1)
  })

  it('uses the Sources panel with no proposal card, keeps one editor through hiding, and exports saved CSV', async () => {
    const edit = vi.fn(
      async (
        _message: number,
        _group: string,
        id: string,
        version: number,
        patch: Record<string, unknown>
      ) => {
        expect(version).toBe(remote.version)
        const item = remote.items.find((item) => item.item_id === id)!
        item.current_revision = {
          ...item.current_revision,
          revision_id: `${id}-${++remote.version}`,
          payload: { ...item.current_revision.payload, ...patch },
        }
        return structuredClone(remote)
      }
    )
    const source = proposalSource(1, [
      {
        proposalGroup: fixture(),
        messageId: 1,
        canAct: true,
        onEditProposalGroupItem: edit,
      },
    ])!
    const { container, rerender } = render(
      <ChatCsvPreviewProvider sessionId="source-test" files={[source]}>
        <p>Chat</p>
      </ChatCsvPreviewProvider>,
      { wrapper: MemoryRouter }
    )
    fireEvent.click(screen.getByRole('button', { name: 'Environment and sources' }))
    fireEvent.click(screen.getByRole('button', { name: 'Review.csv' }))
    const panel = screen.getByRole('complementary', { name: 'CSV preview: Review.csv' })
    expect(await within(panel).findByTestId('proposal-workbook')).toHaveAttribute(
      'data-editable',
      'true'
    )
    expect(container).toContainElement(panel)
    expect(mocks.blob).not.toHaveBeenCalled()
    expect(screen.queryByRole('button', { name: 'Open table' })).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Close CSV preview' }))
    fireEvent.click(screen.getByRole('button', { name: 'Open side panel' }))
    expect(screen.getAllByTestId('proposal-workbook')).toHaveLength(1)
    fireEvent.click(screen.getByRole('button', { name: 'View source' }))
    await waitFor(() => expect(edit).toHaveBeenCalledTimes(2))
    await waitFor(() =>
      expect(panel.querySelector('.cw-raw')).toHaveTextContent('a,create_transaction,a,,10')
    )
    expect(edit.mock.calls.map((call) => call.slice(0, 4))).toEqual([
      [1, 'save-test', 'a', 1],
      [1, 'save-test', 'b', 2],
    ])
    // Removing the persisted source also removes its editor; no stale tab can approve it.
    rerender(
      <ChatCsvPreviewProvider sessionId="source-test" files={[]}>
        <p>Chat</p>
      </ChatCsvPreviewProvider>
    )
    expect(screen.queryByTestId('proposal-workbook')).not.toBeInTheDocument()
    expect(await flushLedgerEditor('save-test', 9)).toBe(9)
    rerender(
      <ChatCsvPreviewProvider sessionId="different-session" files={[source]}>
        <p>New chat</p>
      </ChatCsvPreviewProvider>
    )
    expect(screen.queryByRole('tab', { name: 'Review.csv' })).not.toBeInTheDocument()
    expect(screen.queryByTestId('proposal-workbook')).not.toBeInTheDocument()
  })

  it('keeps a failed save open on tab close and refreshes terminal sources without duplicate tabs', async () => {
    const edit = vi.fn().mockRejectedValue(new Error('Save unavailable'))
    const group = fixture()
    const source = proposalSource(1, [
      {
        proposalGroup: group,
        messageId: 1,
        canAct: true,
        onEditProposalGroupItem: edit,
      },
    ])!
    const { rerender } = render(
      <ChatCsvPreviewProvider sessionId="close-test" files={[source]}>
        <ChatSourceAttachment file={source} />
      </ChatCsvPreviewProvider>,
      { wrapper: MemoryRouter }
    )
    const open = screen.getByRole('button', { name: 'Open Review.csv' })
    expect(open).toHaveTextContent('Open')
    const approvalStatus = screen.getByLabelText('Approval status')
    expect(approvalStatus).toHaveTextContent('Pending review')
    expect(approvalStatus.nextElementSibling).toBe(open)
    expect(screen.getByText('CSV')).toBeInTheDocument()
    fireEvent.click(open)
    await screen.findByTestId('proposal-workbook')
    fireEvent.click(screen.getByRole('button', { name: 'Close Review.csv tab' }))
    await waitFor(() =>
      expect(mocks.toast).toHaveBeenCalledWith(
        'Save unavailable',
        expect.objectContaining({ action: expect.any(Object), cancel: expect.any(Object) })
      )
    )
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(
      screen.queryByText(/Unsaved changes|Saving draft|Loading spreadsheet/)
    ).not.toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Review.csv' })).toBeInTheDocument()
    const rejected = proposalSource(1, [
      {
        ...source.proposals[0],
        proposalGroup: {
          ...group,
          status: 'rejected',
          version: 2,
          items: group.items.map((item) => ({ ...item, status: 'rejected' })),
        },
      },
    ])!
    rerender(
      <ChatCsvPreviewProvider sessionId="close-test" files={[rejected]}>
        <ChatSourceAttachment file={rejected} />
      </ChatCsvPreviewProvider>
    )
    expect(screen.getByLabelText('Approval status')).toHaveTextContent('Rejected')
    expect(screen.getByTestId('proposal-workbook')).toHaveAttribute('data-editable', 'false')
    expect(screen.getAllByRole('tab', { name: 'Review.csv' })).toHaveLength(1)
  })

  it('keeps saved rows after a later failure and retries only remaining edits', async () => {
    let failSecond = true
    const edit = vi.fn(
      async (
        _message: number,
        _group: string,
        id: string,
        version: number,
        patch: Record<string, unknown>
      ) => {
        expect(version).toBe(remote.version)
        if (id === 'b' && failSecond) {
          failSecond = false
          throw new Error('Temporary failure')
        }
        const item = remote.items.find((entry) => entry.item_id === id)!
        item.current_revision = {
          ...item.current_revision,
          revision_id: `${id}-${++remote.version}`,
          payload: { ...item.current_revision.payload, ...patch },
        }
        return structuredClone(remote)
      }
    )
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
      />
    )
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('Temporary failure')
    })
    expect(mocks.toast).toHaveBeenCalledWith(
      'Temporary failure',
      expect.objectContaining({ id: 'proposal-save:reply:1' })
    )
    expect(remote.items[0].current_revision.payload.amount).toBe('10')
    let version = 0
    await act(async () => {
      version = await flushLedgerEditor('save-test', 1)
    })
    expect(version).toBe(3)
    expect(edit.mock.calls.map((args) => args[2])).toEqual(['a', 'b', 'b'])
    await act(async () => {
      expect(await flushLedgerEditor('save-test', 1)).toBe(3)
    })
    expect(edit).toHaveBeenCalledTimes(3)
  })

  it('opens terminal proposals read-only without trying to save or showing status text', async () => {
    const group = fixture()
    group.status = 'rejected'
    for (const item of group.items) item.status = 'rejected'
    render(<ProposalSpreadsheet proposalGroup={group} messageId={1} canAct />)
    expect(screen.getByTestId('proposal-workbook')).toHaveAttribute('data-editable', 'false')
    await act(async () => expect(await flushLedgerEditor('save-test', 1)).toBe(1))
    expect(mocks.read).not.toHaveBeenCalled()
    expect(mocks.toast).not.toHaveBeenCalled()
    expect(
      screen.queryByText(/Unsaved changes|Saving draft|Loading spreadsheet/)
    ).not.toBeInTheDocument()
  })

  it('offers retry and discard in the error toast without an inline error panel', async () => {
    const edit = vi.fn().mockRejectedValue(new Error('Save unavailable'))
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
      />
    )
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('Save unavailable')
    })
    const notification = mocks.toast.mock.calls.at(-1)![1]
    expect(notification.action.props.children).toBe('Retry')
    await act(async () => {
      notification.action.props.onClick()
    })
    expect(edit).toHaveBeenCalledTimes(2)
    expect(notification.cancel.props.children).toBe('Discard')
    act(() => notification.cancel.props.onClick())
    expect(mocks.dismiss).toHaveBeenCalledWith('proposal-save:reply:1')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    expect(screen.queryByText('Discard unsaved table edits')).not.toBeInTheDocument()
  })

  it('does not overwrite a conflicting agent edit', async () => {
    const edit = vi.fn()
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
      />
    )
    remote.items[0].current_revision.payload.amount = '99'
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('changed in Chat')
    })
    expect(edit).not.toHaveBeenCalled()
  })

  it('blocks saving and confirmation when a formula is unresolved', async () => {
    workbook.sheets.create_transaction.cellData[1][2] = { f: '=1/0', v: '#DIV/0!', t: 4 }
    const edit = vi.fn()
    render(
      <ProposalSpreadsheet
        proposalGroup={fixture()}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
      />
    )
    await act(async () => {
      await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('formula')
    })
    expect(mocks.fetch).not.toHaveBeenCalled()
    expect(edit).not.toHaveBeenCalled()
  })
})

it.each([true, false])(
  'compares transaction revision fields before saving (conflict=%s)',
  async (conflict) => {
    const group = fixture()
    group.kind = 'transaction_change'
    group.items = [group.items[0]]
    const item = group.items[0]
    item.action_type = 'revise_transaction'
    item.current_revision.details = { after: { amount: '1', description: 'Lunch' } }
    item.current_revision.payload = {
      transaction_id: 'tx',
      expected_journal_entry_id: 'journal',
      patch: { amount: '1' },
    }
    remote = structuredClone(group)
    workbook = proposalWorkbook(group, proposalSheets([group]), {}) as IWorkbookData
    workbook.sheets.revise_transaction.cellData[1][2] = { v: 10 }
    // An unrelated remote edit is mergeable; an amount edit must never be overwritten.
    const field = conflict ? 'amount' : 'description'
    ;(remote.items[0].current_revision.details.after as Record<string, unknown>)[field] =
      'Changed elsewhere'
    const edit = vi.fn(async () => {
      const saved = structuredClone(remote)
      saved.version += 1
      saved.items[0].current_revision.revision_id = 'saved-revision'
      saved.items[0].current_revision.details.after = {
        ...(saved.items[0].current_revision.details.after as Record<string, unknown>),
        amount: '10',
      }
      return saved
    })
    render(
      <ProposalSpreadsheet
        proposalGroup={group}
        messageId={1}
        canAct
        onEditProposalGroupItem={edit}
      />
    )
    await act(async () => {
      if (conflict)
        await expect(flushLedgerEditor('save-test', 1)).rejects.toThrow('“amount” changed in Chat')
      else await flushLedgerEditor('save-test', 1)
    })
    if (conflict) expect(edit).not.toHaveBeenCalled()
    else expect(edit).toHaveBeenCalledWith(1, 'save-test', 'a', 1, { patch: { amount: '10' } })
  }
)

it('loads one account catalogue and waits for choices before mounting cells', () => {
  mocks.accounts.mockReturnValue({ isPending: true, data: undefined })
  render(<ProposalSpreadsheet proposalGroup={fixture()} messageId={1} canAct />)
  expect(mocks.accounts).toHaveBeenCalledTimes(1)
  expect(screen.queryByTestId('proposal-workbook')).not.toBeInTheDocument()
  expect(screen.getByRole('status', { name: 'Loading' })).toHaveClass('size-4', 'rounded-full')
  expect(screen.getByRole('status')).toHaveTextContent('')
})

it('surfaces account lookup failures instead of leaving all cells loading', () => {
  mocks.accounts.mockReturnValue({ isPending: false, isError: true, data: undefined })
  render(<ProposalSpreadsheet proposalGroup={fixture()} messageId={1} canAct />)
  expect(screen.queryByTestId('proposal-workbook')).not.toBeInTheDocument()
  expect(screen.getByRole('alert')).toHaveTextContent('Could not load choices')
})


it("preserves the workbook for a version acknowledgement and refreshes externally changed revisions", async () => {
	const group = fixture();
	const props = {
		proposalGroup: group,
		messageId: 1,
		canAct: true,
		onEditProposalGroupItem: vi.fn(),
	};
	const view = render(<ProposalSpreadsheet {...props} />);
	view.rerender(
		<ProposalSpreadsheet {...props} proposalGroup={{ ...group, version: 2 }} />,
	);
	expect(mocks.mount).toHaveBeenCalledTimes(1);
	expect(mocks.dispose).not.toHaveBeenCalled();
	console.log(
		"AUDIT_VERSION",
		JSON.stringify({
			mounts: mocks.mount.mock.calls.length,
			disposes: mocks.dispose.mock.calls.length,
		}),
	);
	const changed = structuredClone(group);
	changed.version = 3;
	changed.items[0].current_revision.revision_id = "external-edit";
	changed.items[0].current_revision.payload.amount = "99";
	view.rerender(<ProposalSpreadsheet {...props} proposalGroup={changed} />);
	await waitFor(() => expect(mocks.mount).toHaveBeenCalledTimes(2));
});

it.each([false, true])(
	"keeps an acknowledged save mounted unless the server changes other values (canonical change: %s)",
	async (canonicalChange) => {
		const group = fixture();
		const edit = vi.fn(
			async (
				_message: number,
				_group: string,
				id: string,
				_version: number,
				patch: Record<string, unknown>,
			) => {
				const item = remote.items.find((item) => item.item_id === id)!;
				item.current_revision = {
					...item.current_revision,
					revision_id: `${id}-${++remote.version}`,
					payload: {
						...item.current_revision.payload,
						...patch,
						...(canonicalChange ? { description: "canonical" } : {}),
					},
				};
				return structuredClone(remote);
			},
		);
		const props = {
			proposalGroup: group,
			messageId: 1,
			canAct: true,
			onEditProposalGroupItem: edit,
		};
		const view = render(<ProposalSpreadsheet {...props} />);
		await act(async () => {
			await flushLedgerEditor(group.group_id, group.version);
		});
		view.rerender(
			<ProposalSpreadsheet
				{...props}
				proposalGroup={structuredClone(remote)}
			/>,
		);
		expect(edit).toHaveBeenCalledTimes(2);
		expect(mocks.mount).toHaveBeenCalledTimes(canonicalChange ? 2 : 1);
		// A delayed projection from before the save cannot roll the workbook back.
		view.rerender(<ProposalSpreadsheet {...props} />);
		expect(mocks.mount).toHaveBeenCalledTimes(canonicalChange ? 2 : 1);
	},
);

it("refreshes proposal status even when the revision ID has not changed", () => {
	const group = fixture();
	const props = {
		proposalGroup: group,
		messageId: 1,
		canAct: true,
		onEditProposalGroupItem: vi.fn(),
	};
	const view = render(<ProposalSpreadsheet {...props} />);
	const approved = structuredClone(group);
	approved.version++;
	approved.items.forEach((item) => {
		item.status = "approved";
	});
	view.rerender(<ProposalSpreadsheet {...props} proposalGroup={approved} />);
	expect(mocks.mount).toHaveBeenCalledTimes(2);
	expect(screen.getByTestId("proposal-workbook")).toHaveAttribute(
		"data-editable",
		"false",
	);
});
