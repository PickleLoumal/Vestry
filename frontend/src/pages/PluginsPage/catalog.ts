import budgetPreviewBackground from '@/assets/plugin-backgrounds/budget-preview.png'
import goalPreviewBackground from '@/assets/plugin-backgrounds/goal-preview.png'
import budgetPluginIcon from '@/assets/plugin-icons/budget-tool-mist-sage-fullbleed.png'
import gmailPluginIcon from '@/assets/plugin-icons/gmail.png'
import goalPluginIcon from '@/assets/plugin-icons/goal-tool-ocean-blue-fullbleed.png'
import messagesPluginIcon from '@/assets/plugin-icons/messages.png'
import pdfPluginIcon from '@/assets/plugin-icons/pdf-tool.png'
import spreadsheetPluginIcon from '@/assets/plugin-icons/spreadsheets-tool.png'
import budgetMetadata from '../../../../vestry/runtime/plugins/budget/plugin.json'
import gmailMetadata from '../../../../vestry/runtime/plugins/gmail/plugin.json'
import goalMetadata from '../../../../vestry/runtime/plugins/goal/plugin.json'
import messagesMetadata from '../../../../vestry/runtime/plugins/messages/plugin.json'
import pdfMetadata from '../../../../vestry/runtime/plugins/pdf/plugin.json'
import spreadsheetsMetadata from '../../../../vestry/runtime/plugins/spreadsheets/plugin.json'
import type { PlatformPlugin } from './platformApi'

const pluginCatalog = {
  spreadsheets: spreadsheetsMetadata,
  pdf: pdfMetadata,
  gmail: gmailMetadata,
  messages: messagesMetadata,
  goal: goalMetadata,
  budget: budgetMetadata,
}

export type VestryPluginSkill = {
  name: string
  description: string
}

export type VestryPlugin = {
  id: string
  name: string
  description: string
  category: string
  developer: string
  capabilities: readonly string[]
  prompts: readonly string[]
  overview: string
  appHref: string
  logo: string
  promptAccent: string
  previewBackground: string
  skills: readonly VestryPluginSkill[]
  installation?: PlatformPlugin
}

export const VESTRY_PLUGINS: readonly VestryPlugin[] = [
  {
    ...pluginCatalog.spreadsheets,
    id: 'spreadsheets',
    category: 'Documents & Data',
    developer: 'Vestry',
    capabilities: ['Read', 'Create', 'Edit', 'Export'],
    prompts: [
      'Create an editable monthly budget with formulas and a chart',
      'Review this workbook and explain its assumptions',
      'Update my spreadsheet and check the calculated results',
    ],
    appHref: '/chat',
    logo: spreadsheetPluginIcon,
    promptAccent: '#617a68',
    previewBackground: budgetPreviewBackground,
    skills: [
      {
        name: 'Spreadsheets',
        description: 'Read, create, edit, recalculate, and visually check workbooks',
      },
    ],
  },
  {
    ...pluginCatalog.pdf,
    id: 'pdf',
    category: 'Documents & Data',
    developer: 'Vestry',
    capabilities: ['Read', 'Create', 'Edit', 'Export'],
    prompts: [
      'Read this PDF and summarize the important details',
      'Extract the tables from this scanned statement',
      'Create a PDF report and check every page',
    ],
    appHref: '/chat',
    logo: pdfPluginIcon,
    promptAccent: '#a56b60',
    previewBackground: goalPreviewBackground,
    skills: [
      {
        name: 'PDF',
        description: 'Read documents, inspect scans, create PDFs, and fill forms',
      },
    ],
  },
  {
    ...pluginCatalog.gmail,
    id: 'gmail',
    category: 'Communication',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Read', 'Write'],
    prompts: [
      'Summarize my unread emails',
      'Find this month’s receipts and read the attachments',
      'Draft a reply to my latest email',
    ],
    appHref: '/plugins/gmail',
    logo: gmailPluginIcon,
    promptAccent: '#EA4335',
    previewBackground: goalPreviewBackground,
    skills: [],
  },
  {
    ...pluginCatalog.messages,
    description: 'Read, search, and send messages on your Mac.',
    overview: 'Read, search, and send messages on your Mac.',
    id: 'messages',
    category: 'Communication',
    developer: 'Vestry',
    capabilities: ['Read', 'Search', 'Write'],
    prompts: [
      'Read my latest bank transaction messages',
      'Find recent messages about payments',
      'Summarize my most recent conversations',
    ],
    appHref: '/plugins/messages',
    logo: messagesPluginIcon,
    promptAccent: '#34a853',
    previewBackground: goalPreviewBackground,
    skills: [],
  },
  {
    ...pluginCatalog.goal,
    id: 'goal',
    category: 'Financial Planning',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Write'],
    prompts: [
      'Help me make a trip to the Arctic happen next spring',
      'Keep me on track to reach HK$1 million in net worth by 2030',
      'I want to buy a house within five years',
    ],
    appHref: '/goals',
    logo: goalPluginIcon,
    promptAccent: '#58749b',
    previewBackground: goalPreviewBackground,
    skills: [
      {
        name: 'Goal Planning',
        description: 'Turn an objective into a practical funding plan',
      },
      {
        name: 'Goal Progress Review',
        description: 'Review progress and identify the next useful action',
      },
    ],
  },
  {
    ...pluginCatalog.budget,
    id: 'budget',
    category: 'Financial Planning',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Write'],
    prompts: [
      'Build a monthly budget around my priorities',
      'Review this month and show me where I am off plan',
      'Rebalance my categories without changing my savings target',
    ],
    appHref: '/budgeting',
    logo: budgetPluginIcon,
    promptAccent: '#617a68',
    previewBackground: budgetPreviewBackground,
    skills: [
      {
        name: 'Budget Builder',
        description: 'Build a monthly budget from income and spending priorities',
      },
    ],
  },
]

export function getVestryPlugin(pluginId: string | undefined) {
  return VESTRY_PLUGINS.find((plugin) => plugin.id === pluginId)
}
