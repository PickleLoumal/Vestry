import budgetPreviewBackground from '@/assets/plugin-backgrounds/budget-preview.png'
import goalPreviewBackground from '@/assets/plugin-backgrounds/goal-preview.png'
import budgetPluginIcon from '@/assets/plugin-icons/budget-tool-mist-sage-fullbleed.png'
import goalPluginIcon from '@/assets/plugin-icons/goal-tool-ocean-blue-fullbleed.png'
import gmailPluginIcon from '@/assets/plugin-icons/gmail.png'
import spreadsheetPluginIcon from '@/assets/plugin-icons/spreadsheets-tool.png'
import pdfPluginIcon from '@/assets/plugin-icons/pdf-tool.png'

export type VestryPluginSkill = {
  name: string
  description: string
}

export type VestryPlugin = {
  id: 'goal' | 'budget' | 'gmail' | 'spreadsheets' | 'pdf'
  name: string
  description: string
  longDescription: string
  category: 'Financial Planning' | 'Communication' | 'Documents & Data'
  developer: 'Vestry'
  capabilities: readonly string[]
  prompts: readonly string[]
  overview: string
  appHref: string
  logo: string
  promptAccent: string
  previewBackground: string
  skills: readonly VestryPluginSkill[]
}

export const VESTRY_PLUGINS: readonly VestryPlugin[] = [
  {
    id: 'spreadsheets',
    name: 'Spreadsheets',
    description: 'Create, edit, and analyze spreadsheets',
    longDescription:
      'Read workbooks, build editable models and charts, recalculate formulas, and review the finished pages.',
    category: 'Documents & Data',
    developer: 'Vestry',
    capabilities: ['Read', 'Create', 'Edit', 'Export'],
    prompts: [
      'Create an editable monthly budget with formulas and a chart',
      'Review this workbook and explain its assumptions',
      'Update my spreadsheet and check the calculated results',
    ],
    overview:
      'Work with spreadsheet files directly in chat. Read sheets and cells, build editable formulas and charts, and check recalculated results and page previews before downloading your workbook. Original uploads stay unchanged. Advanced Excel features may need separate review; live Excel and Google Sheets connections are not included.',
    appHref: '/chat',
    logo: spreadsheetPluginIcon,
    promptAccent: '#617a68',
    previewBackground: budgetPreviewBackground,
    skills: [{
      name: 'Spreadsheets',
      description: 'Read, create, edit, recalculate, and visually check workbooks',
    }],
  },
  {
    id: 'pdf',
    name: 'PDF',
    description: 'Read, create, and edit PDF documents',
    longDescription:
      'Read text, tables, and scanned pages, create documents, fill forms, and check the finished PDF.',
    category: 'Documents & Data',
    developer: 'Vestry',
    capabilities: ['Read', 'Create', 'Edit', 'Export'],
    prompts: [
      'Read this PDF and summarize the important details',
      'Extract the tables from this scanned statement',
      'Create a PDF report and check every page',
    ],
    overview:
      'Bring PDF documents into chat to read text and tables, search pages, and inspect scans with OCR and page images. Create reports, combine documents, or fill supported forms, then review the resulting pages before downloading. Answers can refer back to the document pages they use.',
    appHref: '/chat',
    logo: pdfPluginIcon,
    promptAccent: '#a56b60',
    previewBackground: goalPreviewBackground,
    skills: [{
      name: 'PDF',
      description: 'Read documents, inspect scans, create PDFs, and fill forms',
    }],
  },
  {
    id: 'gmail',
    name: 'Gmail',
    description: 'Read and manage Gmail',
    longDescription:
      'Search your inbox, read conversations and attachments, draft and send replies, and organize email.',
    category: 'Communication',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Read', 'Write'],
    prompts: [
      'Summarize my unread emails',
      'Find this month’s receipts and read the attachments',
      'Draft a reply to my latest email',
    ],
    overview:
      'Connect your Google account to work with Gmail directly in Vestry. Search and read messages, analyze attachments, manage drafts, send and forward emails, and organize your inbox with labels, archive, and Trash. You control which tools are enabled and when approval is needed.',
    appHref: '/plugins/gmail',
    logo: gmailPluginIcon,
    promptAccent: '#EA4335',
    previewBackground: goalPreviewBackground,
    skills: [],
  },
  {
    id: 'goal',
    name: 'Goal',
    description: 'Plan, fund, and track your financial goals',
    longDescription:
      'Create and manage financial goals, model funding progress, and keep each plan aligned with your financial position.',
    category: 'Financial Planning',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Write'],
    prompts: [
      'Help me make a trip to the Arctic happen next spring',
      'Keep me on track to reach HK$1 million in net worth by 2030',
      'I want to buy a house within five years',
    ],
    overview:
      'Goal continuously monitors the financial conditions behind each objective. It keeps progress and guardrails in view, helping you stay disciplined and keep your financial behavior aligned with what you want to accomplish.',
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
    id: 'budget',
    name: 'Budget',
    description: 'Build and adjust a budget around your priorities',
    longDescription:
      'Create a practical budget, understand trade-offs, and adjust category targets as your priorities or cash flow change.',
    category: 'Financial Planning',
    developer: 'Vestry',
    capabilities: ['Interactive', 'Write'],
    prompts: [
      'Build a monthly budget around my priorities',
      'Review this month and show me where I am off plan',
      'Rebalance my categories without changing my savings target',
    ],
    overview:
      'Budget helps Vestry create and maintain a practical spending plan. It can review cash flow, explain trade-offs, and rebalance category targets while preserving the commitments that matter.',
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
