import { VestryCard } from '@/components/ui/VestryCard'
import type { ProposalItemView } from '../proposals/types'
import { ProposalStatusPill } from './shared/ProposalStatusPill'

const rows = (value: unknown): Record<string, unknown>[] =>
  Array.isArray(value) ? value.filter((row) => row && typeof row === 'object') : []
const text = (value: unknown) => (value == null ? '未知' : String(value))

export function LedgerHistoryRepairProposal({ item, status = item.status }: { item: ProposalItemView; status?: string }) {
  const { details, impact_snapshot: impact } = item.current_revision
  const accounts = rows(details.accounts)
  const compensations = rows(details.compensations)
  const before = rows(impact.monthly_before)
  const after = rows(impact.monthly_after)
  return (
    <VestryCard>
      <section aria-label="历史余额修复明细" className="space-y-4">
        {status !== 'pending' && <div className="flex justify-end"><ProposalStatusPill status={status} /></div>}
        <p>
          审批表示你确认当前余额正确、所选期间流水完整，并同意作废下面列出的导入补偿。原流水和审计记录会保留。
        </p>
        <p>重建结果依赖上述确认，不能代替银行账单核验。负数开账余额也会原样列出。</p>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <caption className="text-left">账户基准调整；确认的当前原币余额保持不变</caption>
            <thead>
              <tr>
                <th>账户</th>
                <th>原基准</th>
                <th>新基准</th>
                <th>当前余额</th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((a) => (
                <tr key={text(a.account_id)}>
                  <td>
                    {text(a.name)} · {text(a.currency)}
                  </td>
                  <td>
                    {text(a.date_before)} · {text(a.opening_before)}
                  </td>
                  <td>
                    {text(a.date_after)} · {text(a.opening_after)}
                  </td>
                  <td>{text(a.confirmed_current_balance)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <details>
          <summary>审核待作废的补偿记录（{compensations.length} 笔）</summary>
          <ul>
            {compensations.map((c) => (
              <li key={text(c.transaction_id)}>
                {text(c.date)} · {text(c.description)} ·{' '}
                {rows(c.postings)
                  .map(
                    (p) =>
                      `${accounts.find((a) => a.account_id === p.account_id)?.name ?? p.account_id}: ${text(p.amount_signed)} ${text(p.currency)}`
                  )
                  .join('; ')}{' '}
                · {text(c.transaction_id)}
              </li>
            ))}
          </ul>
        </details>
        <details>
          <summary>查看逐月净资产变化</summary>
          <table className="w-full text-sm">
            <thead>
              <tr>
                <th>时点</th>
                <th>修复前</th>
                <th>重建后</th>
              </tr>
            </thead>
            <tbody>
              {after.map((m) => (
                <tr key={text(m.as_of)}>
                  <td>{text(m.as_of)}</td>
                  <td>{text(before.find((b) => b.as_of === m.as_of)?.net_worth)}</td>
                  <td>
                    {text(m.net_worth)} {text(m.reporting_currency)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      </section>
    </VestryCard>
  )
}
