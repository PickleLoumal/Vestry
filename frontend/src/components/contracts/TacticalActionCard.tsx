/**
 * TacticalActionCard - Renders RSU/TLH/Rebalance execution plans
 *
 * Design metaphor: Pilot's pre-flight checklist
 * Emphasizes: Accuracy, step-by-step execution, risk disclosure
 *
 * @see vestry/presentation/schemas/contracts.py - Backend Pydantic models
 *
 * Types are imported from OpenAPI codegen output.
 * Run `just codegen-offline` to regenerate types after backend changes.
 */

import { Badge } from '@/components/common/Badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/Card'
import type { MonetaryAmount, TacticalActionProtocol } from '@/shared/api/types'
import type React from 'react'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'

// Re-export the type for external use
export type TacticalActionProps = TacticalActionProtocol

const urgencyColors = {
  low: 'bg-emerald-500/20 text-emerald-300 border-emerald-500/30',
  medium: 'bg-amber-500/20 text-amber-300 border-amber-500/30',
  high: 'bg-orange-500/20 text-orange-300 border-orange-500/30',
  critical: 'bg-red-500/20 text-red-300 border-red-500/30',
}

const formatAmount = (
  amount: MonetaryAmount | null | undefined,
  reportingCurrency: string
): string => {
  if (!amount || amount.amount === null || amount.amount === undefined) return '—'
  const numericAmount =
    typeof amount.amount === 'string' ? Number.parseFloat(amount.amount) : amount.amount
  if (isNaN(numericAmount)) return '—'
  const formatted = new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: amount.currency || reportingCurrency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(numericAmount)
  return amount.confidence_interval ? `${formatted} ${amount.confidence_interval}` : formatted
}

export const TacticalActionCard: React.FC<TacticalActionProps> = ({
  decision_id,
  summary_card,
  quantitative_impact,
  execution_plan,
  compliance_audit = {},
}) => {
  const { currency: reportingCurrency } = useReportingCurrency()
  const formatMoney = (amount: MonetaryAmount | null | undefined) =>
    reportingCurrency ? formatAmount(amount, reportingCurrency) : '—'
  const isBlocked = compliance_audit?.blocked

  return (
    <Card className="bg-zinc-900/80 border-zinc-700/50 overflow-hidden">
      {/* Header with Urgency Badge */}
      <CardHeader className="pb-3 border-b border-zinc-700/50">
        <div className="flex items-center justify-between">
          <CardTitle className="text-lg font-semibold text-zinc-100">
            {summary_card.headline}
          </CardTitle>
          <Badge className={urgencyColors[summary_card.urgency_level]}>
            {summary_card.urgency_level.toUpperCase()}
          </Badge>
        </div>
        <p className="text-sm text-zinc-400 mt-2">{summary_card.primary_rationale}</p>
      </CardHeader>

      <CardContent className="pt-4 space-y-6">
        {/* Blocked Warning */}
        {isBlocked && (
          <div className="bg-red-500/10 border border-red-500/30 rounded-lg p-4">
            <div className="flex items-center gap-2 text-red-400">
              <span className="text-lg">⛔</span>
              <span className="font-medium">Action Blocked</span>
            </div>
            <p className="text-sm text-red-300 mt-1">
              {compliance_audit.block_reason || 'Compliance check failed'}
            </p>
          </div>
        )}

        {/* Quantitative Impact */}
        <div className="grid grid-cols-2 gap-4">
          {quantitative_impact.cash_inflow_estimate && (
            <div className="bg-emerald-500/10 rounded-lg p-3 border border-emerald-500/20">
              <div className="text-[11px] font-medium text-emerald-400 mb-1">Cash Inflow</div>
              <div className="text-xl font-mono text-emerald-300">
                {formatMoney(quantitative_impact.cash_inflow_estimate)}
              </div>
            </div>
          )}
          {quantitative_impact.tax_liability_reserved && (
            <div className="bg-amber-500/10 rounded-lg p-3 border border-amber-500/20">
              <div className="text-[11px] font-medium text-amber-400 mb-1">Tax Reserved</div>
              <div className="text-xl font-mono text-amber-300">
                {formatMoney(quantitative_impact.tax_liability_reserved)}
              </div>
            </div>
          )}
        </div>

        {/* Execution Plan */}
        <div>
          <h4 className="text-[11px] font-medium text-zinc-400 mb-3 flex items-center gap-2">
            <span>📋</span> Execution Plan
          </h4>
          <div className="space-y-2">
            {execution_plan.map((step) => (
              <div
                key={step.step_number}
                className="flex gap-3 p-3 bg-zinc-800/50 rounded-lg border border-zinc-700/30"
              >
                <div className="flex-shrink-0 w-6 h-6 rounded-full bg-cyan-500/20 text-cyan-400 flex items-center justify-center text-sm font-medium">
                  {step.step_number}
                </div>
                <div className="flex-1">
                  <div className="text-sm text-zinc-200">{step.action}</div>
                  {step.details && <div className="text-xs text-zinc-500 mt-1">{step.details}</div>}
                </div>
                {step.estimated_value && (
                  <div className="text-sm font-mono text-zinc-400">
                    {formatMoney(step.estimated_value)}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Compliance Warnings */}
        {compliance_audit?.warnings && compliance_audit.warnings.length > 0 && (
          <div className="bg-amber-500/10 rounded-lg p-3 border border-amber-500/20">
            <h4 className="text-[11px] font-medium text-amber-400 mb-2">⚠️ Compliance Warnings</h4>
            <ul className="space-y-1">
              {compliance_audit.warnings.map((warning, idx) => (
                <li key={idx} className="text-sm text-amber-300">
                  • {warning}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Guardian Verification */}
        <div className="flex items-center justify-between text-xs text-zinc-500 pt-2 border-t border-zinc-800">
          <div className="flex items-center gap-2">
            {compliance_audit.guardian_verified ? (
              <>
                <span className="text-emerald-400">✓</span>
                <span>Guardian Verified</span>
              </>
            ) : (
              <>
                <span className="text-amber-400">○</span>
                <span>Pending Verification</span>
              </>
            )}
          </div>
          <div className="font-mono text-zinc-600">{decision_id.slice(0, 8)}</div>
        </div>
      </CardContent>
    </Card>
  )
}

export default TacticalActionCard
