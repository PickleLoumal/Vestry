import {
  AiBrowserIcon,
  Analytics01Icon,
  Archive03Icon,
  Book03Icon,
  ComputerIcon,
  FileImportIcon,
  Key01Icon,
  Knowledge02Icon,
  Layers01Icon,
  LayoutAlignLeftIcon,
  SecurityCheckIcon,
  UserCircleIcon,
} from '@hugeicons/core-free-icons'

type SidebarIcon = typeof UserCircleIcon

export type SettingsNavItem = {
  text: string
  href: string
  icon: SidebarIcon
  keywords?: string[]
  /** Prefix match for nested routes (e.g. /settings/memory/dream → Memory). */
  activePrefix?: string
}

export type SettingsNavSection = {
  title: string
  items: SettingsNavItem[]
}

export function buildSettingsSections(
  showTools: boolean,
  showDesktopSettings: boolean
): SettingsNavSection[] {
  const aiItems: SettingsNavItem[] = [
    {
      text: 'AI models',
      href: '/settings/ai-models',
      icon: AiBrowserIcon,
      keywords: ['model selection', 'chat model'],
    },
    {
      text: 'API Keys',
      href: '/settings/ai-providers',
      icon: Key01Icon,
      keywords: ['AI providers', 'provider keys'],
    },
    {
      text: 'AI usage',
      href: '/settings/ai-usage',
      icon: Analytics01Icon,
      keywords: ['token usage', 'request usage'],
    },
    {
      text: 'Skills',
      href: '/settings/skills',
      icon: Knowledge02Icon,
      keywords: ['agent skills'],
    },
    {
      text: 'Memory',
      href: '/settings/memory',
      icon: Book03Icon,
      keywords: ['dream memory', 'user memory'],
      activePrefix: '/settings/memory',
    },
    ...(showTools
      ? [
          {
            text: 'Tools',
            href: '/settings/tools',
            icon: LayoutAlignLeftIcon,
            keywords: ['tool playground'],
          } satisfies SettingsNavItem,
        ]
      : []),
  ]

  return [
    ...(showDesktopSettings
      ? [
          {
            title: 'App',
            items: [
              {
                text: 'Desktop app',
                href: '/settings/desktop',
                icon: ComputerIcon,
                keywords: ['desktop settings', 'menu bar'],
              },
            ],
          } satisfies SettingsNavSection,
        ]
      : []),
    {
      title: 'Personal',
      items: [
        {
          text: 'Profile',
          href: '/settings/profile',
          icon: UserCircleIcon,
          keywords: ['reporting currency', 'personal details', 'account settings'],
        },
        {
          text: 'Privacy and diagnostics',
          href: '/settings/privacy',
          icon: SecurityCheckIcon,
          keywords: ['privacy', 'diagnostics', 'telemetry'],
        },
      ],
    },
    {
      title: 'Finance',
      items: [
        {
          text: 'Categories',
          href: '/settings/categories',
          icon: Layers01Icon,
          keywords: ['transaction categories', 'category settings'],
        },
        {
          text: 'CSV imports',
          href: '/settings/imports/csv',
          icon: FileImportIcon,
          keywords: ['import transactions', 'upload csv'],
        },
      ],
    },
    {
      title: 'AI',
      items: aiItems,
    },
    {
      title: 'Archived',
      items: [
        {
          text: 'Archived chats',
          href: '/settings/archived-chats',
          icon: Archive03Icon,
          keywords: ['chat archive', 'conversation archive'],
        },
      ],
    },
  ]
}
