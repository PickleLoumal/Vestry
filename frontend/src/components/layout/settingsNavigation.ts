import { ComputerIcon } from '@/components/common/computerIcon'
import type { VestryIconName } from '@/components/icons/vestryIconCatalog'
import type { ModelSlotApi } from '@/components/settings/modelPreferences'
import { isModelSettingsSlot } from '@/components/settings/modelPreferences'
import {
  AiBrain01Icon,
  AiChat02Icon,
  Analytics01Icon,
  Archive03Icon,
  BookOpen02Icon,
  CreditCardIcon,
  FileImportIcon,
  Key01Icon,
  Knowledge02Icon,
  SecurityCheckIcon,
  Sun03Icon,
  UserCircleIcon,
} from '@hugeicons/core-free-icons'
import type { IconSvgElement } from '@hugeicons/react'

export type SettingsField = { id: string; text: string; keywords?: readonly string[] }
export type SettingsNavItem = {
  text: string
  href: string
  icon: VestryIconName
  classicIcon: IconSvgElement
  keywords?: readonly string[]
  settings?: readonly SettingsField[]
}
export type SettingsNavSection = { title: string; items: SettingsNavItem[] }
export type SettingsSearchResult = Pick<
  SettingsNavItem,
  'text' | 'href' | 'icon' | 'classicIcon'
> & {
  page?: string
}

export const SETTINGS_PAGES = {
  appearance: {
    text: 'Appearance',
    href: '/settings/appearance',
    icon: 'sun',
    classicIcon: Sun03Icon,
  },
  icons: {
    text: 'Category icons',
    href: '/settings/icons',
    icon: 'color_palette',
    classicIcon: Knowledge02Icon,
  },
  general: {
    text: 'General',
    href: '/settings/general',
    icon: 'electronics',
    classicIcon: ComputerIcon,
  },
  profile: {
    text: 'Profile',
    href: '/settings/profile',
    icon: 'ui_profile',
    classicIcon: UserCircleIcon,
  },
  plan: {
    text: 'Plan & usage',
    href: '/settings/plan-usage',
    icon: 'fin_payment_card',
    classicIcon: CreditCardIcon,
  },
  suggestions: {
    text: 'Suggested prompts',
    href: '/settings/suggested-prompts',
    icon: 'pencil',
    classicIcon: AiChat02Icon,
  },
  memory: {
    text: 'Memory',
    href: '/settings/memory',
    icon: 'ui_book_open',
    classicIcon: BookOpen02Icon,
  },
  models: {
    text: 'AI models',
    href: '/settings/ai-models',
    icon: 'ui_brain',
    classicIcon: AiBrain01Icon,
  },
  keys: {
    text: 'AI providers',
    href: '/settings/ai-providers',
    icon: 'ui_keys',
    classicIcon: Key01Icon,
  },
  usage: {
    text: 'Analytics',
    href: '/settings/ai-usage',
    icon: 'trade_trading_volume_finance_b_r2',
    classicIcon: Analytics01Icon,
  },
  skills: {
    text: 'Skills',
    href: '/settings/skills',
    icon: 'ui_skills_procedure',
    classicIcon: Knowledge02Icon,
  },
  data: {
    text: 'Data controls',
    href: '/settings/data-controls',
    icon: 'ui_data_control',
    classicIcon: SecurityCheckIcon,
  },
  imports: {
    text: 'CSV imports',
    href: '/settings/imports/csv',
    icon: 'ui_file_csv',
    classicIcon: FileImportIcon,
  },
  archived: {
    text: 'Archived chats',
    href: '/settings/archived-chats',
    icon: 'archive_box',
    classicIcon: Archive03Icon,
  },
} as const satisfies Record<string, SettingsNavItem>

// Page controls and search share these labels and stable targets.
export const SETTINGS_FIELDS = {
  appearance: {
    id: 'settings-appearance',
    text: 'Appearance',
    keywords: ['theme', 'light', 'dark', 'system', '外观'],
  },
  font: { id: 'settings-font', text: 'Font', keywords: ['字体', 'Inter', 'SF Pro Rounded', '圆润'] },
  fontWeight: { id: 'settings-font-weight', text: 'Font weight', keywords: ['字重', '粗细', 'bold'] },
  iconStyle: {
    id: 'settings-icon-style',
    text: 'Icon style',
    keywords: ['icons', 'classic', 'vestry', '图标'],
  },
  timezone: { id: 'settings-timezone', text: 'Timezone', keywords: ['time zone', '时区'] },
  currency: { id: 'settings-currency', text: 'Reporting currency', keywords: ['currency', '币种'] },
  menuBar: { id: 'settings-menu-bar', text: 'Show in menu bar', keywords: ['菜单栏'] },
  autoCheckUpdates: {
    id: 'settings-auto-check-updates',
    text: 'Automatically check for updates',
    keywords: ['updates', '自动检查更新'],
  },
  autoDownloadUpdates: {
    id: 'settings-auto-download-updates',
    text: 'Automatically download updates',
    keywords: ['updates', '自动下载更新'],
  },
  releaseChannel: {
    id: 'settings-release-channel',
    text: 'Release channel',
    keywords: ['production', 'beta', '发布渠道'],
  },
  checkUpdates: {
    id: 'settings-check-updates',
    text: 'Check for updates',
    keywords: ['updates', '检查更新'],
  },
  avatar: { id: 'settings-avatar', text: 'Change profile photo', keywords: ['avatar', '头像'] },
  name: { id: 'settings-display-name', text: 'Display name', keywords: ['姓名', '昵称'] },
  username: { id: 'settings-username', text: 'Username', keywords: ['用户名'] },
  bookkeeping: {
    id: 'settings-bookkeeping-activity',
    text: 'Bookkeeping activity',
    keywords: ['heatmap', '记账', '热力图'],
  },
  suggestions: {
    id: 'settings-suggestions-enabled',
    text: 'Suggested prompts',
    keywords: ['enable suggestions'],
  },
  suggestionModel: {
    id: 'settings-suggestion-model',
    text: 'Model',
    keywords: ['suggestion model', '模型'],
  },
  frequency: {
    id: 'settings-frequency',
    text: 'Update frequency',
    keywords: ['daily', 'weekly', 'manual only', '更新频率'],
  },
  prompt: { id: 'settings-prompt', text: 'Prompt', keywords: ['edit prompt', '提示词'] },
  ledger: {
    id: 'settings-source-ledger',
    text: 'Finances and goals',
    keywords: ['accounts', 'transactions', '财务', '目标'],
  },
  conversations: {
    id: 'settings-source-conversations',
    text: 'Recent conversations',
    keywords: ['chats', '对话'],
  },
  memorySource: { id: 'settings-source-memory', text: 'Memory', keywords: ['记忆'] },
  web: { id: 'settings-source-web', text: 'Web research', keywords: ['web search', '网页搜索'] },
  update: {
    id: 'settings-update-suggestions',
    text: 'Update now',
    keywords: ['refresh suggestions', '手动更新'],
  },
  learn: {
    id: 'settings-memory-learn',
    text: 'Learn from conversations',
    keywords: ['remember', '学习对话'],
  },
  useMemory: {
    id: 'settings-memory-use',
    text: 'Use memory in answers',
    keywords: ['回答使用记忆'],
  },
  organize: { id: 'settings-memory-organize', text: 'Organize memory', keywords: ['整理记忆'] },
  history: {
    id: 'settings-memory-history',
    text: 'Organization history',
    keywords: ['updates', '整理历史'],
  },
  deepseek: { id: 'desktop-key-deepseek', text: 'DeepSeek API key' },
  typesafe: { id: 'desktop-key-typesafe', text: 'TypeSafe API key (Jev)' },
  openai: { id: 'desktop-key-openai', text: 'OpenAI API key', keywords: ['GPT', 'API billing'] },
  chatgpt: { id: 'settings-chatgpt', text: 'ChatGPT account', keywords: ['OpenAI', 'subscription', 'sign in', '订阅', '登录'] },
  activity: { id: 'settings-token-activity', text: 'Token activity' },
  requests: { id: 'settings-recent-requests', text: 'Recent requests' },
  plan: {
    id: 'settings-plan',
    text: 'Current plan',
    keywords: ['membership', 'subscription', '套餐', '计费'],
  },
  monthlyUsage: {
    id: 'settings-monthly-usage',
    text: 'Usage this cycle',
    keywords: ['monthly usage', 'tokens', '月度用量'],
  },
  modelUsage: { id: 'settings-model-usage', text: 'Usage by model', keywords: ['模型占比'] },
  dailyUsage: { id: 'settings-daily-usage', text: 'Daily usage', keywords: ['每日用量'] },
  providerCost: {
    id: 'settings-provider-cost',
    text: 'Provider cost',
    keywords: ['cost', '费用'],
  },
  tokenLimit: {
    id: 'settings-monthly-token-limit',
    text: 'Monthly tokens',
    keywords: ['quota', 'limit', '额度'],
  },
  extraUsage: {
    id: 'settings-extra-usage',
    text: 'On-Demand Usage',
    keywords: ['extra usage', 'overage', '超额'],
  },
  spendLimit: {
    id: 'settings-spend-limit',
    text: 'Spend Limit',
    keywords: ['monthly spend', '消费上限'],
  },
  analytics: {
    id: 'settings-analytics',
    text: 'Share product analytics',
    keywords: ['usage analytics'],
  },
  crashes: {
    id: 'settings-crash-reports',
    text: 'Send crash reports',
    keywords: ['errors', '崩溃报告'],
  },
  export: {
    id: 'settings-export-backup',
    text: 'Export backup',
    keywords: ['export local data', '备份'],
  },
  restore: {
    id: 'settings-restore-backup',
    text: 'Restore backup',
    keywords: ['restore local data', '恢复备份'],
  },
  installation: {
    id: 'settings-installation-id',
    text: 'Installation ID',
    keywords: ['pseudonymous', 'reset id'],
  },
  feedback: { id: 'settings-queued-feedback', text: 'Queued feedback' },
  reset: {
    id: 'settings-reset-data',
    text: 'Reset Vestry data',
    keywords: ['reset account', 'start over', '重置账户'],
  },
  upload: {
    id: 'csv-upload-heading',
    text: 'Statement file',
    keywords: ['upload csv', '账单文件'],
  },
  imports: { id: 'csv-import-history', text: 'Import history', keywords: ['导入历史'] },
} satisfies Record<string, SettingsField>

export function settingHref(page: { href: string }, field: SettingsField) {
  return `${page.href}#${field.id}`
}

export function searchSettings(
  sections: SettingsNavSection[],
  query: string
): SettingsSearchResult[] {
  const normalized = query.trim().toLowerCase().replace(/\s+/g, ' ')
  if (!normalized) return []
  const terms = normalized.split(' ')
  const matches = (value: string) => terms.every((term) => value.toLowerCase().includes(term))
  const results: SettingsSearchResult[] = []
  for (const { items } of sections)
    for (const item of items) {
      const settings = (item.settings ?? []).filter((setting) =>
        matches([setting.text, ...(setting.keywords ?? [])].join(' '))
      )
      if (matches(item.text) || (!settings.length && matches((item.keywords ?? []).join(' ')))) {
        results.push({ text: item.text, href: item.href, icon: item.icon, classicIcon: item.classicIcon })
      }
      for (const setting of settings)
        results.push({
          text: setting.text,
          href: settingHref(item, setting),
          icon: item.icon,
          classicIcon: item.classicIcon,
          page: item.text,
        })
    }
  const rank = ({ text }: SettingsSearchResult) => {
    const name = text.toLowerCase()
    return name === normalized ? 0 : name.startsWith(normalized) ? 1 : matches(name) ? 2 : 3
  }
  return results.sort((a, b) => rank(a) - rank(b))
}

export function buildSettingsSections(
  showDesktopSettings: boolean,
  modelSlots: ModelSlotApi[] = []
): SettingsNavSection[] {
  const p = SETTINGS_PAGES
  const f = SETTINGS_FIELDS
  return [
    {
      title: 'General',
      items: [
        {
          ...p.general,
          settings: [
            f.timezone,
            f.currency,
            ...(showDesktopSettings
              ? [f.menuBar, f.autoCheckUpdates, f.autoDownloadUpdates, f.releaseChannel, f.checkUpdates]
              : []),
          ],
        },
        { ...p.appearance, settings: [f.appearance, f.iconStyle, f.font, f.fontWeight] },
        { ...p.icons, keywords: ['icon', 'palette', 'gradient', 'color', '图标', '渐变', '配色'] },
        { ...p.profile, settings: [f.avatar, f.name, f.username, f.bookkeeping] },
        {
          ...p.plan,
          keywords: ['billing', '用量'],
          settings: [
            f.plan,
            f.monthlyUsage,
            f.modelUsage,
            f.dailyUsage,
            f.providerCost,
            f.tokenLimit,
            f.extraUsage,
            f.spendLimit,
          ],
        },
        { ...p.usage, keywords: ['AI usage', 'tokens', 'cost'], settings: [f.activity, f.requests] },
      ],
    },
    {
      title: 'Agent',
      items: [
        {
          ...p.models,
          settings: modelSlots
            .filter(isModelSettingsSlot)
            .map((slot) => ({ id: `settings-model-${slot.slot}`, text: slot.title })),
        },
        { ...p.keys, keywords: ['providers', 'credentials', 'API keys'], settings: [f.deepseek, f.typesafe, f.openai, f.chatgpt] },
        { ...p.memory, settings: [f.learn, f.useMemory, f.organize, f.history] },
        {
          ...p.suggestions,
          keywords: ['suggestions', 'personalized prompts'],
          settings: [
            f.suggestions,
            f.suggestionModel,
            f.frequency,
            f.ledger,
            f.conversations,
            f.memorySource,
            f.web,
            f.prompt,
            f.update,
          ],
        },
        p.skills,
      ],
    },
    {
      title: 'Data & privacy',
      items: [
        {
          ...p.data,
          keywords: ['privacy', 'danger zone'],
          settings: [
            f.analytics,
            f.crashes,
            ...(showDesktopSettings ? [f.export, f.restore] : []),
            f.installation,
            f.feedback,
            f.reset,
          ],
        },
        p.archived,
      ],
    },
  ]
}
