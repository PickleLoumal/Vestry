import { ArrowUpRight01Icon } from '@/components/common/sharpArrowIcons'
import { SidebarTitle } from '@/components/layout/SidebarTitle'
import { MenuTimeline, MENU_TIMELINE_ROW_CLASS } from '@/components/ui/MenuTimeline'
import { VestrySelectionMenuOption } from '@/components/ui/vestry-selection-menu'
import { useChangelogFeed } from '@/hooks/useChangelogFeed'
import { CHANGELOG_URL } from '@/lib/changelogFeed'
import { HugeiconsIcon } from '@hugeicons/react'

const shortDate = new Intl.DateTimeFormat('en-GB', {
  day: 'numeric',
  month: 'short',
  timeZone: 'UTC',
})

export function HelpWhatsNew({ onSelect }: { onSelect: () => void }) {
  const releases = useChangelogFeed()
  const openChangelog = (url = CHANGELOG_URL) => {
    onSelect()
    window.open(url, '_blank', 'noopener,noreferrer')
  }
  const marker = (latest = false) => (
    <span
      className={`relative z-10 size-1.5 rounded-full border ${
        latest ? 'border-[#93c5fd] bg-[#93c5fd]' : 'border-muted-foreground bg-background'
      }`}
    />
  )

  return (
    <section aria-label="What's new" className="pt-3">
      <p className="mb-1 text-xs font-normal leading-4 tracking-[-0.01em] text-subtle">
        What's new
      </p>
      <MenuTimeline>
        {releases.data?.releases.map((release, index) => (
          <VestrySelectionMenuOption
            key={release.id}
            aria-label={release.title}
            className={`group sidebar-menu-typography ${MENU_TIMELINE_ROW_CLASS}`}
            data-sidebar-title-row
            label={<SidebarTitle>{release.title}</SidebarTitle>}
            icon={marker(index === 0)}
            value={
              <time dateTime={release.date_published} className="text-[10px]">
                {shortDate.format(new Date(release.date_published))}
              </time>
            }
            selected={false}
            showCheck={false}
            onSelect={() => openChangelog(release.url)}
          />
        ))}
        <VestrySelectionMenuOption
          label="Full changelog"
          className={`sidebar-menu-typography ${MENU_TIMELINE_ROW_CLASS}`}
          icon={marker()}
          value={<HugeiconsIcon icon={ArrowUpRight01Icon} size={14} aria-hidden />}
          selected={false}
          showCheck={false}
          onSelect={() => openChangelog()}
        />
      </MenuTimeline>
    </section>
  )
}
