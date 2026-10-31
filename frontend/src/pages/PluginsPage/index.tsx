import { AccountsWorkspaceHeader } from '@/components/accounts/AccountsWorkspaceHeader'
import { GmailPluginActions } from './GmailPluginActions'
import { VestryFilterPill } from '@/components/ui/VestryFilterPill'
import { VestrySearchInput } from '@/components/ui/VestrySearchInput'
import { Switch } from '@/components/ui/switch'
import {
  BubbleChatIcon,
  Knowledge02Icon,
  PackageOpenIcon,
  Settings02Icon,
} from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/react'
import { motion } from 'motion/react'
import { type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate, useParams } from 'react-router'
import { VESTRY_PLUGINS, type VestryPlugin, getVestryPlugin } from './catalog'
import './PluginsPage.css'

const BUTTON_BASE =
  'no-drag inline-flex cursor-interaction items-center justify-center gap-1 rounded-lg border whitespace-nowrap select-none focus:outline-none focus-visible:ring-1 focus-visible:ring-token-focus-border disabled:cursor-not-allowed disabled:opacity-40'
const BUTTON_TOOLBAR = 'h-token-button-composer px-2 py-0 text-base leading-[18px]'
const BUTTON_GHOST =
  'border-transparent text-token-text-tertiary enabled:hover:bg-token-list-hover-background data-[state=open]:bg-token-list-hover-background'
const BUTTON_PRIMARY =
  'border-token-border bg-token-foreground text-token-dropdown-background enabled:hover:bg-token-foreground/80'

function pluginPromptChatHref(plugin: VestryPlugin, prompt: string) {
  const params = new URLSearchParams({
    new: '1',
    prefill: `@${plugin.name} ${prompt}`,
    plugin: plugin.id,
  })
  return `/chat?${params.toString()}`
}

function MoreIcon() {
  return (
    <svg aria-hidden="true" className="size-5" fill="currentColor" viewBox="0 0 20 20">
      <circle cx="4.5" cy="10" r="1.25" />
      <circle cx="10" cy="10" r="1.25" />
      <circle cx="15.5" cy="10" r="1.25" />
    </svg>
  )
}

function PromptArrowIcon() {
  return (
    <svg aria-hidden="true" className="size-3.5" fill="none" viewBox="0 0 16 16">
      <path
        d="M3.5 8h8M8.5 4.5 12 8l-3.5 3.5"
        stroke="currentColor"
        strokeLinecap="round"
        strokeLinejoin="round"
        strokeWidth="1.25"
      />
    </svg>
  )
}

function FloatingMenu({
  children,
  label,
  onClose,
  width = 'w-44',
}: { children: ReactNode; label: string; onClose: () => void; width?: string }) {
  const menuRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const closeOnEscape = (event: KeyboardEvent) => event.key === 'Escape' && onClose()
    const closeOutside = (event: PointerEvent) => {
      if (!menuRef.current?.contains(event.target as Node)) onClose()
    }
    document.addEventListener('keydown', closeOnEscape)
    document.addEventListener('pointerdown', closeOutside)
    return () => {
      document.removeEventListener('keydown', closeOnEscape)
      document.removeEventListener('pointerdown', closeOutside)
    }
  }, [onClose])

  return (
    <motion.div
      animate={{ opacity: 1, scale: 1, y: 0 }}
      aria-label={label}
      className={`absolute top-[calc(100%+4px)] right-0 z-50 ${width} origin-top-right rounded-xl border border-token-border bg-token-main-surface-primary p-1 shadow-lg`}
      initial={{ opacity: 0, scale: 0.98, y: -2 }}
      ref={menuRef}
      role="menu"
      transition={{ duration: 0.12, ease: 'easeOut' }}
    >
      {children}
    </motion.div>
  )
}

function MenuItem({
  children,
  icon,
  onClick,
}: { children: ReactNode; icon?: ReactNode; onClick: () => void }) {
  return (
    <button
      className="flex h-8 w-full items-center gap-2 rounded-lg px-2 text-left text-sm text-token-foreground hover:bg-token-list-hover-background"
      onClick={onClick}
      role="menuitem"
      type="button"
    >
      {icon}
      {children}
    </button>
  )
}

function PluginActions({ compact = false, plugin }: { compact?: boolean; plugin: VestryPlugin }) {
  const [menuOpen, setMenuOpen] = useState(false)
  const navigate = useNavigate()
  const tryNow = () => navigate(pluginPromptChatHref(plugin, plugin.prompts[0]))

  if (plugin.id === 'gmail') return <GmailPluginActions compact={compact} onTry={tryNow} />

  if (compact) {
    return (
      // biome-ignore lint/a11y/useKeyWithClickEvents: this wrapper only prevents its nested native buttons from opening the parent card.
      <div className="relative" onClick={(event) => event.stopPropagation()}>
        <button
          aria-label={`More actions for ${plugin.name}`}
          className={`${BUTTON_BASE} ${BUTTON_GHOST} size-7 p-0`}
          data-state={menuOpen ? 'open' : 'closed'}
          onClick={() => setMenuOpen((value) => !value)}
          type="button"
        >
          <MoreIcon />
        </button>
        {menuOpen ? (
          <FloatingMenu label={`${plugin.name} actions`} onClose={() => setMenuOpen(false)}>
            <MenuItem
              icon={<HugeiconsIcon icon={BubbleChatIcon} size={16} strokeWidth={1.6} />}
              onClick={tryNow}
            >
              Try now
            </MenuItem>
            <MenuItem
              icon={<HugeiconsIcon icon={Settings02Icon} size={16} strokeWidth={1.6} />}
              onClick={() => navigate(`/plugins/${plugin.id}`)}
            >
              Manage
            </MenuItem>
          </FloatingMenu>
        ) : null}
      </div>
    )
  }

  return (
    <div className="flex items-center gap-2">
      <div className="relative">
        <button
          aria-label={`More actions for ${plugin.name}`}
          className={`${BUTTON_BASE} ${BUTTON_GHOST} size-8 p-0`}
          data-state={menuOpen ? 'open' : 'closed'}
          onClick={() => setMenuOpen((value) => !value)}
          type="button"
        >
          <MoreIcon />
        </button>
        {menuOpen ? (
          <FloatingMenu label={`${plugin.name} actions`} onClose={() => setMenuOpen(false)}>
            <MenuItem onClick={() => navigate(plugin.appHref)}>Open in Vestry</MenuItem>
          </FloatingMenu>
        ) : null}
      </div>
      <button
        className={`${BUTTON_BASE} ${BUTTON_TOOLBAR} ${BUTTON_PRIMARY} gap-1.5 px-3`}
        onClick={tryNow}
        type="button"
      >
        <HugeiconsIcon icon={BubbleChatIcon} size={16} strokeWidth={1.6} />
        Try now
      </button>
    </div>
  )
}

function PluginLogo({
  plugin,
  size = 'large',
}: { plugin: Pick<VestryPlugin, 'logo' | 'name'>; size?: 'large' | 'small' }) {
  return (
    <div
      className={`flex shrink-0 items-center justify-center overflow-hidden border border-token-border-default bg-transparent ${size === 'large' ? 'size-[60px] rounded-2xl' : 'size-10 rounded-lg'}`}
    >
      <img
        alt={`${plugin.name} plugin icon`}
        className="h-full w-full object-contain"
        src={plugin.logo}
      />
    </div>
  )
}

function PluginCard({
  active,
  onOpen,
  plugin,
}: { active: boolean; onOpen: () => void; plugin: VestryPlugin }) {
  return (
    <div
      className={`group !cursor-interaction flex flex-col justify-center gap-2.5 rounded-2xl border border-transparent p-2.5 outline-none hover:bg-token-foreground/5 focus-visible:ring-1 focus-visible:ring-token-focus-border ${active ? 'bg-token-foreground/5' : ''}`}
      data-plugin-card={plugin.id}
      data-search-result-active={active ? 'true' : 'false'}
      onClick={onOpen}
      onKeyDown={(event) => {
        if (event.key === 'Enter' || event.key === ' ') {
          event.preventDefault()
          onOpen()
        }
      }}
      // biome-ignore lint/a11y/useSemanticElements: the source card contains nested action buttons, so it cannot itself be a native button.
      role="button"
      tabIndex={0}
    >
      <div className="flex items-center gap-3">
        <PluginLogo plugin={plugin} size="small" />
        <div className="flex min-w-0 flex-1 items-center gap-2">
          <div className="flex min-w-0 flex-1 flex-col justify-center gap-0.5">
            <div className="truncate font-medium text-token-foreground">{plugin.name}</div>
            <div className="line-clamp-1 text-sm leading-relaxed text-token-text-secondary">
              {plugin.description}
            </div>
          </div>
          <PluginActions compact plugin={plugin} />
        </div>
      </div>
    </div>
  )
}

function EmptyState({ title }: { title: string }) {
  return (
    <div className="flex min-h-48 flex-col items-center justify-center gap-1 px-4 text-center">
      <div className="font-medium text-token-foreground">{title}</div>
      <div className="text-sm text-token-text-secondary">
        Plugins will appear here when they’re available.
      </div>
    </div>
  )
}

export function PluginsPage() {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [tab, setTab] = useState('Public')
  const [activeIndex, setActiveIndex] = useState(-1)

  const matches = useMemo(() => {
    if (tab !== 'Public') return []
    const normalized = query.trim().toLocaleLowerCase()
    return VESTRY_PLUGINS.filter((plugin) =>
      `${plugin.name} ${plugin.description} ${plugin.category}`
        .toLocaleLowerCase()
        .includes(normalized)
    )
  }, [query, tab])

  function moveActive(direction: number) {
    if (!matches.length) return
    setActiveIndex((current) => {
      const next =
        current < 0
          ? direction > 0
            ? 0
            : matches.length - 1
          : (current + direction + matches.length) % matches.length
      window.requestAnimationFrame(() =>
        document
          .querySelector(`[data-plugin-card="${matches[next].id}"]`)
          ?.scrollIntoView({ block: 'nearest' })
      )
      return next
    })
  }

  return (
    <div
      className="plugins-page-root flex h-full min-h-0 w-full min-w-0 flex-col overflow-hidden text-base"
      data-plugin-view="directory"
    >
      <AccountsWorkspaceHeader breadcrumbs={[{ label: 'Plugins', icon: PackageOpenIcon }]} />
      <div
        className="relative h-full min-h-0 flex-1 overflow-x-hidden overflow-y-auto [scrollbar-gutter:stable]"
        data-plugin-directory-scroll
      >
        <main
          className="vestry-page-container flex min-h-full w-full flex-col overflow-x-hidden p-4 select-none"
          aria-label="Plugins"
        >
          <h1 className="sr-only">Plugins</h1>
          <div className="mx-auto w-full max-w-[800px]">
            <fieldset className="flex flex-wrap gap-2">
              <legend className="sr-only">Filter plugins</legend>
              {[
                { label: 'Public', count: VESTRY_PLUGINS.length },
                { label: 'Workspace', count: 0 },
                { label: 'Personal', count: 0 },
              ].map((option) => (
                <VestryFilterPill
                  count={option.count}
                  key={option.label}
                  label={option.label}
                  onClick={() => {
                    setTab(option.label)
                    setActiveIndex(-1)
                  }}
                  selected={tab === option.label}
                />
              ))}
            </fieldset>

            <VestrySearchInput
              containerClassName="mt-5"
              label="Search plugins"
              onChange={(event) => {
                setQuery(event.target.value)
                setActiveIndex(-1)
              }}
              onKeyDown={(event) => {
                if (event.key === 'ArrowDown') {
                  event.preventDefault()
                  moveActive(1)
                }
                if (event.key === 'ArrowUp') {
                  event.preventDefault()
                  moveActive(-1)
                }
                if (event.key === 'Enter' && activeIndex >= 0)
                  navigate(`/plugins/${matches[activeIndex].id}`)
              }}
              placeholder="Search plugins"
              value={query}
            />

            {tab !== 'Public' ? (
              <EmptyState
                title={tab === 'Personal' ? 'No personal plugins yet' : 'No workspace plugins yet'}
              />
            ) : null}
            {tab === 'Public' && matches.length === 0 ? (
              <EmptyState title="No plugins found" />
            ) : null}
            {tab === 'Public' && matches.length > 0 ? (
              <div className="mt-7 flex min-h-0 flex-col gap-8">
                <section className="flex flex-col gap-2">
                  <h2 className="px-2 text-lg leading-6 font-medium text-token-foreground">
                    {query.trim() ? 'Results' : 'Featured'}
                  </h2>
                  <div className="@container/skills-grid">
                    <div className="grid grid-cols-1 gap-x-7 gap-y-4 @min-[581px]/skills-grid:grid-cols-2">
                      {matches.map((plugin, index) => (
                        <PluginCard
                          active={index === activeIndex}
                          key={plugin.id}
                          onOpen={() => navigate(`/plugins/${plugin.id}`)}
                          plugin={plugin}
                        />
                      ))}
                    </div>
                  </div>
                </section>
              </div>
            ) : null}
          </div>
        </main>
      </div>
    </div>
  )
}

function DetailSection({
  children,
  count,
  title,
}: { children: ReactNode; count?: number; title: string }) {
  return (
    <section className="group/section flex flex-col gap-4 [--sectioned-page-leading-inset:var(--detail-page-inline-inset,0px)]">
      <div className="flex items-center justify-between gap-3 border-b border-token-border-light pe-0.5 pb-2 text-token-foreground [padding-inline-start:var(--sectioned-page-leading-inset,0.5rem)]">
        <h2 className="flex min-h-7 items-center gap-1.5 text-lg leading-6 font-medium">
          {title}
          {count == null ? null : (
            <span className="text-token-input-placeholder-foreground">{count}</span>
          )}
        </h2>
      </div>
      <div className="flex flex-col gap-1">{children}</div>
    </section>
  )
}

function ResourceRow({
  actions,
  description,
  logo,
  name,
}: { actions: ReactNode; description?: string; logo?: string; name: string }) {
  return (
    <div className="group flex min-w-0 items-center gap-2.5 rounded-xl px-[var(--detail-page-inline-inset)] py-2">
      {logo ? (
        <span className="flex size-10 shrink-0 items-center justify-center rounded-md">
          <img alt="" className="size-4 rounded-sm object-contain" src={logo} />
        </span>
      ) : (
        <span className="flex size-6 shrink-0 items-center justify-center text-token-text-secondary">
          <HugeiconsIcon aria-hidden icon={Knowledge02Icon} size={18} strokeWidth={1.5} />
        </span>
      )}
      <div className="min-w-0 flex-1">
        <div className="truncate font-medium text-token-foreground">{name}</div>
        {description ? (
          <div className="line-clamp-1 text-sm text-token-text-secondary">{description}</div>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-2">{actions}</div>
    </div>
  )
}

function InformationRow({ children, label }: { children: ReactNode; label: string }) {
  return (
    <div className="grid min-h-8 grid-cols-[minmax(9rem,1fr)_minmax(0,2fr)] items-start gap-4 py-1 text-sm">
      <dt className="text-token-text-secondary">{label}</dt>
      <dd className="min-w-0 break-words text-token-foreground">{children}</dd>
    </div>
  )
}

export function PluginDetailPage() {
  const { pluginId } = useParams<{ pluginId: string }>()
  const navigate = useNavigate()
  const plugin = getVestryPlugin(pluginId)
  const [skillEnabled, setSkillEnabled] = useState<Record<string, boolean>>({})

  if (!plugin) {
    return (
      <div className="plugins-page-root flex h-full min-h-0 items-center justify-center px-6 text-center">
        <div>
          <h1 className="heading-xl">Plugin not found</h1>
          <button
            className={`${BUTTON_BASE} ${BUTTON_TOOLBAR} mt-4 border-token-border bg-token-bg-fog`}
            onClick={() => navigate('/plugins')}
            type="button"
          >
            Back to Plugins
          </button>
        </div>
      </div>
    )
  }

  const activatePrompt = (prompt: string) => navigate(pluginPromptChatHref(plugin, prompt))

  return (
    <div
      className="plugins-page-root flex h-full min-h-0 w-full min-w-0 flex-col text-base"
      data-plugin-detail
      data-plugin-view="detail"
    >
      <AccountsWorkspaceHeader
        breadcrumbs={[
          {
            label: 'Plugins',
            to: '/plugins',
            icon: PackageOpenIcon,
          },
          {
            label: plugin.name,
            iconNode: (
              <img
                alt=""
                aria-hidden="true"
                className="size-[15px] shrink-0 rounded-[4px] object-contain"
                src={plugin.logo}
              />
            ),
          },
        ]}
      />
      <div
        className="relative h-full min-h-0 flex-1 overflow-x-hidden overflow-y-auto [scrollbar-gutter:stable]"
        data-plugin-detail-scroll
      >
        <div className="flex min-h-full flex-col px-toolbar pt-8 pb-panel select-none">
          <main className="@container mx-auto w-full max-w-[var(--thread-content-max-width)] [--detail-page-inline-inset:var(--plugins-row-padding-x)] [--detail-page-section-gap:calc(var(--spacing)*6)]">
            <div className="flex flex-col gap-[var(--detail-page-section-gap)]">
              <header className="flex flex-col gap-4 px-[var(--detail-page-inline-inset,0px)]">
                <div className="flex">
                  <PluginLogo plugin={plugin} />
                </div>
                <div className="flex min-w-0 flex-wrap items-start justify-between gap-4">
                  <div className="flex min-w-0 flex-1 basis-64 flex-col gap-1.5">
                    <h1 className="heading-lg min-w-0 break-words text-token-foreground">
                      {plugin.name}
                    </h1>
                    <p className="text-base text-token-text-secondary">{plugin.description}</p>
                  </div>
                  <div className="flex max-w-full shrink-0 items-center gap-2">
                    <PluginActions plugin={plugin} />
                  </div>
                </div>
              </header>

              <div className="relative mx-[var(--detail-page-inline-inset)] flex justify-center overflow-hidden rounded-2xl px-4 py-8 sm:px-8">
                <img
                  alt=""
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 h-full w-full object-cover"
                  src={plugin.previewBackground}
                />
                <div className="absolute inset-0 bg-token-bg-primary/70" />
                <div className="relative flex w-full max-w-[640px] flex-col items-center gap-4">
                  {plugin.prompts.map((prompt) => (
                    <button
                      className="text-size-chat w-fit max-w-full overflow-hidden rounded-2xl bg-token-bg-primary/75 py-2 pe-1.5 ps-2 text-start whitespace-nowrap text-token-foreground outline-hidden hover:bg-token-bg-primary focus-visible:bg-token-bg-primary focus-visible:ring-1 focus-visible:ring-token-focus-border"
                      key={prompt}
                      onClick={() => activatePrompt(prompt)}
                      type="button"
                    >
                      <span className="flex items-center gap-1.5">
                        <span className="min-w-0 flex-1 truncate whitespace-nowrap">
                          <img
                            alt=""
                            className="me-1 inline size-4 rounded-sm align-[-3px]"
                            src={plugin.logo}
                          />
                          <span style={{ color: plugin.promptAccent }}>{plugin.name}</span> {prompt}
                        </span>
                        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-token-foreground/10 text-token-foreground">
                          <PromptArrowIcon />
                        </span>
                      </span>
                    </button>
                  ))}
                </div>
              </div>

              <p className="px-[var(--detail-page-inline-inset)] text-size-chat leading-relaxed text-token-text-secondary">
                {plugin.overview}
              </p>

              {plugin.skills.length > 0 && (
                <DetailSection count={plugin.skills.length} title="Skills">
                  {plugin.skills.map((skill) => (
                    <ResourceRow
                      actions={
                        <Switch
                          checked={skillEnabled[skill.name] ?? true}
                          aria-label={`${skillEnabled[skill.name] === false ? 'Enable' : 'Disable'} ${skill.name}`}
                          className="data-[state=checked]:bg-[#5856d6] data-[state=unchecked]:bg-surface-pressed"
                          onCheckedChange={(checked) =>
                            setSkillEnabled((current) => ({ ...current, [skill.name]: checked }))
                          }
                        />
                      }
                      description={skill.description}
                      key={skill.name}
                      name={skill.name}
                    />
                  ))}
                </DetailSection>
              )}

              <DetailSection title="Information">
                <dl className="px-[var(--detail-page-inline-inset)]">
                  <InformationRow label="Capabilities">
                    {plugin.capabilities.join(', ')}
                  </InformationRow>
                  <InformationRow label="Developer">{plugin.developer}</InformationRow>
                  <InformationRow label="Category">{plugin.category}</InformationRow>
                </dl>
              </DetailSection>
            </div>
          </main>
        </div>
      </div>
    </div>
  )
}
