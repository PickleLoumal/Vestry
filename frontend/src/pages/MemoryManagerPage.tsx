import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { ArrowReloadHorizontalIcon } from '@/components/common/sharpArrowIcons'
import {
  MemorySourceDialog,
  MemoryTopicBody,
  MemoryTopicHeading,
} from '@/components/memory/MemoryTopicView'
import { Button } from '@/components/ui/Button'
import { toastIcons } from '@/components/ui/toast-icons'
import { toast } from 'sonner'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { Skeleton } from '@/components/ui/skeleton'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import {
  VestrySelection,
  vestrySelectionMenuOptionClassName,
} from '@/components/ui/vestry-selection-menu'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { type MemoryDeletionResponse, useMemoryEdit, useMemoryWiki } from '@/hooks/useMemoryFiles'
import { cn } from '@/lib/utils'
import type { WikiSource, WikiWrite } from '@/shared/api/generated/model'
import {
  Add01Icon,
  ArrowUpRight01Icon,
  BookOpen02Icon,
  Briefcase01Icon,
  BulbIcon,
  Delete02Icon,
  Layers01Icon,
  Link01Icon,
  PencilEdit02Icon,
  Settings02Icon,
  Target02Icon,
  UserGroupIcon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { formatDistanceToNow } from 'date-fns'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router'

const labels: Record<string, string> = {
  entities: 'People & organizations',
  people: 'People',
  projects: 'Projects',
  preferences: 'Preferences',
  concepts: 'Concepts',
  topics: 'Topics',
  domains: 'Domains',
  comparisons: 'Comparisons',
}
const groupLabel = (group: string) =>
  labels[group] ?? group.replaceAll('-', ' ').replace(/^./, (s) => s.toUpperCase())

export function MemoryManagerPage() {
  const { me } = useUserAuth()
  const userId = me?.id ?? null
  const wiki = useMemoryWiki(userId)
  const edit = useMemoryEdit(userId)
  const [search, setSearch] = useState('')
  const [group, setGroup] = useState('all')
  const [params, setParams] = useSearchParams()
  const selected = params.get('topic')
  const [editor, setEditor] = useState<{ id?: string; data: WikiWrite } | null>(null)
  const [newGroup, setNewGroup] = useState(false)
  const [forget, setForget] = useState(false)
  const [source, setSource] = useState<WikiSource | null>(null)
  const pages = wiki.data?.pages ?? []
  const groups = [...new Set(pages.map((p) => p.id.split('/')[0]))].sort()
  const page = pages.find((p) => p.id === selected)
  const filtered = pages.filter(
    (p) =>
      (group === 'all' || p.id.startsWith(`${group}/`)) &&
      [p.title, p.summary, p.body, ...(p.aliases ?? [])]
        .join(' ')
        .toLowerCase()
        .includes(search.toLowerCase())
  )
  const open = (id: string) => {
    setParams({ topic: id })
    setForget(false)
    edit.reset()
  }
  const openEditor = () => {
    edit.reset()
    setNewGroup(false)
    setEditor(
      page
        ? {
            id: page.id,
            data: {
              title: page.title,
              summary: page.summary,
              group: page.id.split('/')[0],
              body: page.body,
              aliases: page.aliases,
            },
          }
        : { data: { title: '', summary: '', group: groups[0] ?? 'topics', body: '', aliases: [] } }
    )
  }
  return (
    <div className="flex h-full w-full flex-col bg-background">
      <AccountsWorkspaceHeader
        breadcrumbs={[
          { label: 'Memory', to: '/memory', icon: BookOpen02Icon },
          ...(page ? [{ label: page.title }] : []),
        ]}
      />
      <main
        className="min-h-0 flex-1 overflow-y-auto px-6 pb-12 pt-8 lg:px-10"
        aria-label="Memory workspace"
      >
        <div className="mx-auto max-w-7xl">
          <header className="mb-8 flex flex-wrap items-start justify-between gap-6">
            {page ? (
              <Link to="/memory" className="text-2xl font-medium tracking-[-0.03em]">
                Memory
              </Link>
            ) : (
              <MemoryTopicHeading title="Memory" />
            )}
            <VestrySearchInput
              label="Search memory"
              placeholder="Search memory"
              value={search}
              onChange={(e) => {
                setSearch(e.target.value)
                if (page) setParams({})
              }}
              containerClassName="w-full sm:w-80"
            />
          </header>
          {wiki.isPending ? (
            <div className="space-y-4">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-48 w-full rounded-xl" />
            </div>
          ) : wiki.error ? (
            <div role="alert" className="rounded-xl border p-6">
              Could not load your memory.{' '}
              <Button variant="ghost" onClick={() => void wiki.refetch()}>
                Retry
              </Button>
            </div>
          ) : (
            <>
              {edit.error && !editor && (
                <p role="alert" className="mb-5 text-sm text-destructive">
                  {edit.error.message}
                </p>
              )}
              <div className="grid items-start gap-8 md:grid-cols-[220px_minmax(0,1fr)] lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-10">
                <nav aria-label="Memory groups" className="flex flex-col gap-px md:sticky md:top-0">
                  {['all', ...groups].map((item) => {
                    const icon =
                      item === 'all'
                        ? Layers01Icon
                        : ['people', 'entities'].includes(item)
                          ? UserGroupIcon
                          : ['projects', 'workstreams'].includes(item)
                            ? Briefcase01Icon
                            : item === 'concepts'
                              ? BulbIcon
                              : item === 'goals'
                                ? Target02Icon
                                : BookOpen02Icon
                    return (
                      <button
                        type="button"
                        key={item}
                        onClick={() => {
                          setGroup(item)
                          setParams({})
                        }}
                        aria-pressed={group === item}
                        className={cn(
                          vestrySelectionMenuOptionClassName,
                          'mx-0 h-8 w-full px-2.5',
                          group === item
                            ? 'bg-muted/90'
                            : 'text-secondary-text hover:bg-muted/90 hover:text-foreground'
                        )}
                      >
                        <HugeiconsIcon
                          icon={icon}
                          size={15}
                          strokeWidth={1.6}
                          className="shrink-0"
                          aria-hidden
                        />
                        {item === 'all' ? 'All' : groupLabel(item)}
                      </button>
                    )
                  })}
                </nav>
                <div className="min-w-0">
                  {page ? (
                    <>
                      <header className="mb-9">
                        <MemoryTopicHeading title={page.title} updatedAt={page.updated_at} />
                      </header>
                      <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_240px]">
                        <MemoryTopicBody
                          page={page}
                          pages={pages}
                          onOpenTopic={open}
                          onOpenSource={setSource}
                        />
                        <aside className="space-y-7 pt-6 lg:pt-0" aria-label="Memory connections">
                          <section aria-label="Memory actions" className="border-b pb-4">
                            <button
                              type="button"
                              onClick={openEditor}
                              disabled={!userId || edit.isPending}
                              className={cn(
                                vestrySelectionMenuOptionClassName,
                                'h-8 hover:bg-muted/90 disabled:opacity-50'
                              )}
                            >
                              <HugeiconsIcon
                                icon={PencilEdit02Icon}
                                size={15}
                                strokeWidth={1.6}
                                aria-hidden
                              />
                              Edit
                            </button>
                            <button
                              type="button"
                              disabled={edit.isPending}
                              onClick={() => {
                                edit.reset()
                                setForget(true)
                              }}
                              className={cn(
                                vestrySelectionMenuOptionClassName,
                                'h-8 hover:bg-muted/90 disabled:opacity-50'
                              )}
                            >
                              <HugeiconsIcon
                                icon={Delete02Icon}
                                size={15}
                                strokeWidth={1.6}
                                aria-hidden
                              />
                              Delete
                            </button>
                          </section>
                          {(
                            [
                              ['Related', page.links ?? []],
                              ['Linked from', page.backlinks ?? []],
                            ] as const
                          ).map(([label, ids]) =>
                            ids.length ? (
                              <section key={label} aria-label={label}>
                                <h2 className="mb-3 flex items-center gap-2 text-xs font-medium text-muted-foreground">
                                  <HugeiconsIcon
                                    icon={Link01Icon}
                                    size={13}
                                    strokeWidth={1.6}
                                    aria-hidden
                                  />
                                  {label}
                                </h2>
                                <div className="space-y-2">
                                  {ids.map((id) => (
                                    <button
                                      type="button"
                                      key={id}
                                      className="block text-left text-sm hover:underline"
                                      onClick={() => open(id)}
                                    >
                                      {pages.find((p) => p.id === id)?.title ?? id}
                                    </button>
                                  ))}
                                </div>
                              </section>
                            ) : null
                          )}
                          {(page.sources ?? []).length > 0 && (
                            <section aria-label="Sources">
                              <h2 className="mb-3 text-xs font-medium text-muted-foreground">
                                Sources
                              </h2>
                              <ol className="space-y-3">
                                {(page.sources ?? []).map((item, i) => (
                                  <li key={`${item.path}-${i}`}>
                                    <button
                                      type="button"
                                      className="flex w-full gap-2 text-left text-xs leading-5 hover:underline"
                                      onClick={() => setSource(item)}
                                    >
                                      <span className="text-muted-foreground">{i + 1}.</span>
                                      {item.label}
                                      <HugeiconsIcon
                                        icon={ArrowUpRight01Icon}
                                        className="ml-auto shrink-0"
                                        size={12}
                                        strokeWidth={1.6}
                                        aria-hidden
                                      />
                                    </button>
                                  </li>
                                ))}
                              </ol>
                            </section>
                          )}
                        </aside>
                      </div>
                    </>
                  ) : (
                    <>
                      <header className="mb-4 flex items-start justify-between gap-4">
                        <div>
                          <h2 className="text-base font-medium">
                            {group === 'all' ? 'All memory' : groupLabel(group)}
                          </h2>
                          <p className="mt-1 text-xs text-muted-foreground">
                            {filtered.length} {filtered.length === 1 ? 'page' : 'pages'}
                          </p>
                        </div>
                        <div className="flex items-center gap-2">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={openEditor}
                            disabled={!userId || wiki.isPending}
                          >
                            <HugeiconsIcon
                              icon={Add01Icon}
                              size={14}
                              strokeWidth={1.6}
                              aria-hidden
                            />{' '}
                            New memory
                          </Button>
                          <Button
                            type="button"
                            variant="ghost"
                            size="icon-sm"
                            className="size-8 text-secondary-text"
                            aria-label="Refresh memory"
                            title="Refresh memory"
                            disabled={!userId || wiki.isFetching}
                            onClick={() => void wiki.refetch()}
                          >
                            <HugeiconsIcon
                              icon={ArrowReloadHorizontalIcon}
                              size={14}
                              strokeWidth={1.5}
                              className={
                                wiki.isFetching ? 'animate-spin motion-reduce:animate-none' : undefined
                              }
                              aria-hidden
                            />
                          </Button>
                          <Link
                            to="/settings/memory"
                            aria-label="Memory settings"
                            className="flex size-8 items-center justify-center rounded-lg border text-secondary-text hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                          >
                            <HugeiconsIcon
                              icon={Settings02Icon}
                              size={16}
                              strokeWidth={1.6}
                              aria-hidden
                            />
                          </Link>
                        </div>
                      </header>
                      {filtered.length ? (
                        <div>
                          {filtered.map((item) => (
                            <button
                              type="button"
                              key={item.id}
                              onClick={() => open(item.id)}
                              className={cn(
                                vestrySelectionMenuOptionClassName,
                                'h-auto min-h-16 gap-6 py-2.5 hover:bg-muted/90'
                              )}
                            >
                              <div className="min-w-0 flex-1">
                                <h3 className="truncate text-sm font-medium leading-5">
                                  {item.title}
                                </h3>
                                <p className="mt-0.5 truncate text-sm leading-5 text-muted-foreground">
                                  {item.summary}
                                </p>
                              </div>
                              <time
                                dateTime={item.updated_at}
                                className="shrink-0 text-xs text-muted-foreground"
                              >
                                {formatDistanceToNow(new Date(item.updated_at), {
                                  addSuffix: true,
                                })}
                              </time>
                            </button>
                          ))}
                        </div>
                      ) : (
                        <div className="py-16 text-center">
                          <HugeiconsIcon
                            icon={BookOpen02Icon}
                            size={26}
                            strokeWidth={1.6}
                            className="mx-auto mb-4 text-muted-foreground"
                            aria-hidden
                          />
                          <h2 className="text-sm font-medium">
                            {search || group !== 'all'
                              ? 'No matching topics'
                              : 'Your knowledge grows here'}
                          </h2>
                          <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-muted-foreground">
                            {search || group !== 'all'
                              ? 'Try another search or group.'
                              : 'Meaningful details from your conversations become connected, source-backed topics. You can also add one yourself.'}
                          </p>
                        </div>
                      )}
                    </>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </main>
      <Dialog
        open={editor !== null}
        onOpenChange={(value) => {
          if (!value && !edit.isPending) setEditor(null)
        }}
      >
        <DialogContent className="max-w-2xl" showClose aria-describedby={undefined}>
          <DialogTitle>{editor?.id ? 'Edit memory' : 'New memory'}</DialogTitle>
          {editor && (
            <form
              className="space-y-4"
              onSubmit={(event) => {
                event.preventDefault()
                edit.mutate(editor, {
                  onSuccess: (result) => {
                    setEditor(null)
                    if (result && typeof result === 'object' && 'id' in result)
                      open(String(result.id))
                  },
                })
              }}
            >
              <label className="block text-xs text-muted-foreground">
                Title
                <input
                  required
                  maxLength={120}
                  value={editor.data.title}
                  onChange={(e) =>
                    setEditor({ ...editor, data: { ...editor.data, title: e.target.value } })
                  }
                  className="mt-1.5 w-full rounded-md border px-3 py-2 text-sm text-foreground"
                />
              </label>
              <div>
                <label htmlFor="memory-group" className="block text-xs text-muted-foreground">
                  Group
                </label>
                <VestrySelection
                  id="memory-group"
                  ariaLabel="Group"
                  value={newGroup ? '__new_group__' : editor.data.group}
                  options={[
                    ...[...new Set([...groups, ...(!newGroup ? [editor.data.group] : [])])].map(
                      (item) => ({ value: item, label: groupLabel(item) })
                    ),
                    { value: '__new_group__', label: 'New group…' },
                  ]}
                  triggerClassName="mt-1.5"
                  viewportClassName="max-h-64 overflow-y-auto"
                  onValueChange={(value) => {
                    const creating = value === '__new_group__'
                    setNewGroup(creating)
                    setEditor({
                      ...editor,
                      data: { ...editor.data, group: creating ? '' : value },
                    })
                  }}
                />
                {newGroup && (
                  <input
                    required
                    autoFocus
                    aria-label="New group name"
                    placeholder="e.g. industry-research"
                    pattern="[a-z0-9][a-z0-9-]{0,39}"
                    value={editor.data.group}
                    onChange={(e) =>
                      setEditor({ ...editor, data: { ...editor.data, group: e.target.value } })
                    }
                    className="mt-2 w-full rounded-md border px-3 py-2 text-sm text-foreground"
                  />
                )}
              </div>
              <label className="block text-xs text-muted-foreground">
                Summary
                <input
                  required
                  maxLength={300}
                  value={editor.data.summary}
                  onChange={(e) =>
                    setEditor({ ...editor, data: { ...editor.data, summary: e.target.value } })
                  }
                  className="mt-1.5 w-full rounded-md border px-3 py-2 text-sm text-foreground"
                />
              </label>
              <label className="block text-xs text-muted-foreground">
                Content
                <textarea
                  required
                  rows={10}
                  value={editor.data.body}
                  onChange={(e) =>
                    setEditor({ ...editor, data: { ...editor.data, body: e.target.value } })
                  }
                  className="mt-1.5 max-h-[40vh] w-full resize-y rounded-md border px-3 py-2 text-sm leading-6 text-foreground"
                />
              </label>
              {edit.error && (
                <p role="alert" className="text-sm text-destructive">
                  {edit.error.message}
                </p>
              )}
              <div className="flex justify-end gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  disabled={edit.isPending}
                  onClick={() => setEditor(null)}
                >
                  Cancel
                </Button>
                <Button type="submit" disabled={edit.isPending}>
                  Save memory
                </Button>
              </div>
            </form>
          )}
        </DialogContent>
      </Dialog>
      <Dialog open={forget && Boolean(page)} onOpenChange={setForget}>
        <DialogContent className="max-w-md" aria-describedby={undefined}>
          <DialogTitle>Delete {page?.title}?</DialogTitle>
          <p className="text-sm leading-6 text-muted-foreground">
            This topic will stop influencing answers. Your original conversations stay available,
            and automatic updates will not recreate this topic.
          </p>
          {edit.error && (
            <p role="alert" className="text-sm text-destructive">
              {edit.error.message}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setForget(false)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={edit.isPending}
              onClick={() =>
                page &&
                edit.mutate(
                  { id: page.id },
                  {
                    onSuccess: (result) => {
                      const deleted = result as MemoryDeletionResponse
                      setForget(false)
                      setParams({})
                      const toastId = toast.success('Memory deleted', {
                        icon: toastIcons.delete,
                        duration: 10000,
                        action: (
                          <Button
                            size="xs"
                            className="ml-auto"
                            onClick={() => {
                              toast.dismiss(toastId)
                              edit.mutate({ restore: deleted.undo }, {
                                onSuccess: () => {
                                  setParams({ topic: deleted.undo.page.id })
                                  toast.success('Memory restored', { icon: toastIcons.undo })
                                },
                                onError: (error) => toast.error('Could not restore memory', {
                                  description: error.message,
                                }),
                              })
                            }}
                          >
                            Undo
                          </Button>
                        ),
                      })
                    },
                    onError: (error) => toast.error('Could not delete memory', { description: error.message }),
                  }
                )
              }
            >
              Delete memory
            </Button>
          </div>
        </DialogContent>
      </Dialog>
      <MemorySourceDialog userId={userId} source={source} onClose={() => setSource(null)} />
    </div>
  )
}
