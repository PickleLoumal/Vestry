import type { LogChunk } from '@/shared/api/streaming'
import type { RunTimelineItem, WorkActivityItem } from './types'

const workActivityCount = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value) && value >= 0 ? value : null

const PREPARATION = {
  preparing: {
    started: 'Preparing your request',
    completed: 'Prepared your request',
    failed: 'Could not prepare your request',
  },
  reviewing_context: {
    started: 'Reviewing relevant context',
    completed: 'Reviewed relevant context',
    failed: 'Could not review relevant context',
  },
  matching_capabilities: {
    started: 'Matching relevant capabilities',
    completed: 'Checked relevant capabilities',
    failed: 'Could not match relevant capabilities',
  },
  assembling_context: {
    started: 'Assembling analysis context',
    completed: 'Assembled analysis context',
    failed: 'Could not assemble analysis context',
  },
  preparing_verification: {
    started: 'Preparing source verification',
    completed: 'Prepared source verification',
    failed: 'Could not prepare source verification',
  },
  starting_analysis: {
    started: 'Starting model analysis',
    completed: 'Started model analysis',
    failed: 'Could not start model analysis',
  },
}

type PreparationItem = WorkActivityItem & { activityKey: keyof typeof PREPARATION }

// Older saved turns recorded these stages as log text. Completed labels are
// recognized here so that they follow the same visibility rules as typed events.
const legacyStages = new Map<string, Pick<PreparationItem, 'activityKey' | 'status'>>()
for (const activityKey of Object.keys(PREPARATION) as PreparationItem['activityKey'][]) {
  for (const status of ['started', 'completed', 'failed'] as const) {
    legacyStages.set(PREPARATION[activityKey][status], { activityKey, status })
  }
}

export function preparationFromLegacyLog(itemId: string, step: LogChunk): PreparationItem | undefined {
  const stage = legacyStages.get(step.action.trim())
  if (!stage) return
  const metadata = step.metadata ?? {}
  if (metadata.tool || metadata.tool_name || metadata.call_id || metadata.display || metadata.output || metadata.result || metadata.summary) return
  return { kind: 'work_activity', itemId, ...stage, metadata }
}

export const isPreparationActivity = (item: RunTimelineItem): item is PreparationItem =>
  item.kind === 'work_activity' && Object.hasOwn(PREPARATION, item.activityKey)

/** Select the current startup phase for the turn's one live heading. */
export function activePreparationLabel(items: RunTimelineItem[]): string | undefined {
  let current: PreparationItem | undefined
  for (const item of items) {
    if (!isPreparationActivity(item)) continue
    // Verification setup runs inside the enclosing assembly span.
    if (
      item.activityKey === 'preparing_verification' &&
      current?.activityKey === 'assembling_context' &&
      current.status === 'started'
    ) continue
    current = item
  }
  return current?.status === 'started' ? PREPARATION[current.activityKey].started : undefined
}

export const workActivityAction = (item: WorkActivityItem): string | null => {
  if (isPreparationActivity(item)) {
    return item.status === 'failed' ? PREPARATION[item.activityKey].failed : null
  }
  return null
}

export const isEvidenceCheck = (item: RunTimelineItem): item is WorkActivityItem & { activityKey: 'checking_evidence' } =>
  item.kind === 'work_activity' && item.activityKey === 'checking_evidence'

const statusLabels = {
  en: {
    completedActivities: (n: number) => `Completed ${n} activities`,
    failedCalls: (n: number, total: number, allTools: boolean) => `${n === total ? n : n + ' / ' + total} ${allTools ? 'tool calls' : 'activities'} failed`,
    matches: (n: number, truncated: boolean) => `${n} ${n === 1 ? 'match' : 'matches'}${truncated ? ' · truncated' : ''}`,
    automation: { list: 'automations', get: 'automation configuration', capabilities: 'available automation tools', skills: 'available automation skills', runs: 'run history', memory: 'automation memory' },
    document: { search: ['Searching', 'Searched'], inspect: ['Inspecting', 'Inspected'] },
    compaction: { started: 'Compacting context', completed: 'Context compacted', automatic: 'Context automatically compacted', failed: 'Could not compact context' },
    thinking: 'Thinking', checking: 'Checking evidence', checked: 'Evidence checked',
    claims: (n: number) => `${n} claim${n === 1 ? '' : 's'}`,
    values: (n: number) => `${n} numeric value${n === 1 ? '' : 's'}`,
    citations: (n: number) => `${n} citation group${n === 1 ? '' : 's'}`,
    failed: 'Evidence check failed', flagged: 'Issues flagged',
    reading: 'Reading', read: 'Read', learning: 'Learning', learned: 'Learned', readFailed: 'Failed to read',
    market: { fx: 'FX rate', quotes: 'price history', macro: 'macro indicators', reading: 'Looking up', read: 'Looked up', error: 'failed', cancelled: 'stopped', unknown: 'outcome unknown', unavailable: 'data unavailable', partial: 'partial data' },
    calculation: { inProgress: 'Calculating metrics', success: 'Calculated metrics', error: 'Calculation failed', unknown: 'Calculation outcome unknown' },
  },
  Hans: {
    completedActivities: (n: number) => `已完成 ${n} 项活动`,
    failedCalls: (n: number, total: number, allTools: boolean) => `${n === total ? n : n + ' / ' + total} 项${allTools ? '调用' : '活动'}失败`,
    matches: (n: number, truncated: boolean) => `${n} 项匹配${truncated ? ' · 已截断' : ''}`,
    automation: { list: '自动化任务', get: '自动化配置', capabilities: '可用工具', skills: '可用技能', runs: '运行记录', memory: '自动化记忆' },
    document: { search: ['正在搜索', '已搜索'], inspect: ['正在查看', '已查看'] },
    compaction: { started: '正在压缩上下文', completed: '已压缩上下文', automatic: '上下文已自动压缩', failed: '上下文压缩失败' },
    thinking: '思考中', checking: '正在核对证据', checked: '已核对证据',
    claims: (n: number) => `${n} 项陈述`,
    values: (n: number) => `${n} 个数值`,
    citations: (n: number) => `${n} 组引用`,
    failed: '证据核对失败', flagged: '发现待核对项',
    reading: '正在读取', read: '已读取', learning: '正在学习', learned: '已学习', readFailed: '读取失败',
    market: { fx: '汇率', quotes: '历史行情', macro: '宏观指标', reading: '正在查询', read: '已查询', error: '失败', cancelled: '已停止', unknown: '结果未知', unavailable: '暂无数据', partial: '部分数据' },
    calculation: { inProgress: '正在计算指标', success: '已计算指标', error: '指标计算失败', unknown: '指标计算结果未知' },
  },
  Hant: {
    completedActivities: (n: number) => `已完成 ${n} 項活動`,
    failedCalls: (n: number, total: number, allTools: boolean) => `${n === total ? n : n + ' / ' + total} 項${allTools ? '呼叫' : '活動'}失敗`,
    matches: (n: number, truncated: boolean) => `${n} 項符合${truncated ? ' · 已截斷' : ''}`,
    automation: { list: '自動化任務', get: '自動化設定', capabilities: '可用工具', skills: '可用技能', runs: '執行記錄', memory: '自動化記憶' },
    document: { search: ['正在搜尋', '已搜尋'], inspect: ['正在查看', '已查看'] },
    compaction: { started: '正在壓縮上下文', completed: '已壓縮上下文', automatic: '上下文已自動壓縮', failed: '上下文壓縮失敗' },
    thinking: '思考中', checking: '正在核對證據', checked: '已核對證據',
    claims: (n: number) => `${n} 項陳述`,
    values: (n: number) => `${n} 個數值`,
    citations: (n: number) => `${n} 組引用`,
    failed: '證據核對失敗', flagged: '發現待核對項目',
    reading: '正在讀取', read: '已讀取', learning: '正在學習', learned: '已學習', readFailed: '讀取失敗',
    market: { fx: '匯率', quotes: '歷史行情', macro: '宏觀指標', reading: '正在查詢', read: '已查詢', error: '失敗', cancelled: '已停止', unknown: '結果未知', unavailable: '暫無資料', partial: '部分資料' },
    calculation: { inProgress: '正在計算指標', success: '已計算指標', error: '指標計算失敗', unknown: '指標計算結果未知' },
  },
}

export function workStatusLabels(locale = navigator.language) {
  if (!/^zh(?:-|$)/i.test(locale)) return statusLabels.en
  return new Intl.Locale(locale).maximize().script === 'Hant' ? statusLabels.Hant : statusLabels.Hans
}

export function evidenceCheckLabel(item: WorkActivityItem, locale?: string) {
  const labels = workStatusLabels(locale)
  if (item.status === 'failed') return labels.failed
  const checked = workActivityCount(item.metadata.checked_mention_count)
  const total = workActivityCount(item.metadata.total_mention_count)
  const progress = checked !== null && total !== null && total > 0 ? ` ${checked}/${total}` : ''
  if (item.status === 'started') return labels.checking + progress
  const flags = item.metadata.verification_status === 'flagged' ? ` · ${labels.flagged}` : ''
  const citations = workActivityCount(item.metadata.checked_citation_group_count)
  if (citations === null) return labels.checked + progress + flags
  const claims = workActivityCount(item.metadata.checked_claim_count)
  const counts = [claims === null ? null : labels.claims(claims), checked === null ? null : labels.values(checked), labels.citations(citations)]
  return [labels.checked, ...counts.filter(Boolean)].join(' · ') + flags
}

export function compactionLabel(item: Extract<RunTimelineItem, { kind: 'context_compaction' }>, locale?: string) {
  const labels = workStatusLabels(locale).compaction
  return item.status === 'completed' && item.source === 'automatic' ? labels.automatic : labels[item.status]
}
