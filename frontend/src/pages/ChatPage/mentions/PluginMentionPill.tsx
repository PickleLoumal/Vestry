import { getVestryPlugin } from '@/pages/PluginsPage/catalog'
import { useNavigate } from 'react-router'
import type { PluginChatMention } from './types'

export function PluginMentionPill({ mention }: { mention: PluginChatMention }) {
  const navigate = useNavigate()
  const plugin = getVestryPlugin(mention.id)
  const label = plugin?.name ?? mention.label_snapshot

  return (
    <span className="relative inline-flex align-middle" style={{ font: 'inherit' }}>
      <button
        type="button"
        onClick={(event) => {
          event.preventDefault()
          event.stopPropagation()
          if (plugin) navigate(`/plugins/${encodeURIComponent(plugin.id)}`)
        }}
        disabled={!plugin}
        className="inline-flex h-5 max-w-full items-center gap-1 rounded-md bg-transparent px-0.5 align-middle text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-border-strong disabled:cursor-default disabled:opacity-70"
        style={{ font: 'inherit' }}
        data-plugin-mention-id={mention.id}
        aria-label={`Plugin ${label}`}
      >
        {plugin ? (
          <img
            src={plugin.logo}
            alt=""
            aria-hidden="true"
            className="size-4 shrink-0 rounded-[4px] object-contain"
          />
        ) : null}
        <span className="max-w-[16rem] truncate" style={{ font: 'inherit' }}>
          {label}
        </span>
      </button>
    </span>
  )
}
