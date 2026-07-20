/**
 * SimulationMatrixCard - Renders Buy vs Rent / FIRE planning comparisons
 *
 * Design: Native output style matching SDUI SectionRenderer
 * - Uses same gap/spacing as SectionRenderer (gap-6, mb-8)
 * - Section labels: text-[11px] font-medium text-zinc-500
 * - No container wrapper, flows naturally with transcript
 */

import type { MonetaryAmount, StrategicSimulationMatrix } from '@/shared/api/types'
import type React from 'react'
import { useReportingCurrency } from '@/hooks/useReportingCurrency'

export type SimulationMatrixProps = StrategicSimulationMatrix

const formatAmount = (
  amount: MonetaryAmount | null | undefined,
  reportingCurrency: string
): string => {
  if (!amount || amount.amount === null || amount.amount === undefined) return '—'
  const numericAmount =
    typeof amount.amount === 'string' ? Number.parseFloat(amount.amount) : amount.amount
  if (isNaN(numericAmount)) return '—'
  return new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: amount.currency || reportingCurrency,
    minimumFractionDigits: 0,
    maximumFractionDigits: 0,
  }).format(numericAmount)
}

export const SimulationMatrixCard: React.FC<SimulationMatrixProps> = ({
  simulation_title,
  simulation_horizon,
  scenarios,
  decision_metrics,
  sensitivity_analysis,
  monte_carlo_iterations,
}) => {
  const { currency: reportingCurrency } = useReportingCurrency()
  return (
    <div className="flex flex-col gap-6 w-full">
      {/* Header - inline with content flow */}
      <div className="text-[16px] font-normal text-zinc-900 leading-relaxed">
        {simulation_title}
        <span className="text-zinc-500 ml-3">
          {simulation_horizon}
          {monte_carlo_iterations && ` · ${monte_carlo_iterations.toLocaleString()} simulations`}
        </span>
      </div>

      {/* Scenarios as Sections */}
      {scenarios.map((scenario) => {
        const isRecommended = scenario.scenario_id === decision_metrics.recommended_scenario

        return (
          <div
            key={scenario.scenario_id}
            className="w-full mb-8 last:mb-0 animate-in fade-in slide-in-from-bottom-2 duration-300"
          >
            {/* Section Label */}
            <div className="flex items-center gap-2 mb-4">
              {isRecommended && <div className="w-1.5 h-1.5 rounded-full bg-emerald-500" />}
              <span className="text-[11px] font-medium text-zinc-500">
                {scenario.scenario_name}
              </span>
              {isRecommended && (
                <span className="text-[10px] font-medium text-emerald-600 bg-emerald-50 px-1.5 py-0.5 rounded-sm">
                  Recommended
                </span>
              )}
            </div>

            {/* Section Content - Vertical Layout: Metrics first, then Description */}
            <div className="flex flex-col gap-6">
              {/* Metrics Row */}
              <div className="flex flex-row gap-x-12 gap-y-4">
                <div>
                  <div className="text-[11px] font-medium text-zinc-500 mb-1">Net Worth</div>
                  <div className="text-xl font-medium text-zinc-900 tabular-nums">
                    {reportingCurrency
                      ? formatAmount(scenario.outcome.net_worth_outcome, reportingCurrency)
                      : '—'}
                  </div>
                </div>

                <div>
                  <div className="text-[11px] font-medium text-zinc-500 mb-1">Liquidity</div>
                  <div className="flex items-center gap-2 mt-1">
                    <div className="w-16 h-1 bg-zinc-100 rounded-full overflow-hidden">
                      <div
                        className="h-full bg-zinc-400 rounded-full"
                        style={{ width: `${scenario.outcome.liquidity_score}%` }}
                      />
                    </div>
                    <span className="text-[11px] text-zinc-600 tabular-nums">
                      {scenario.outcome.liquidity_score}
                    </span>
                  </div>
                </div>

                <div>
                  <div className="text-[11px] font-medium text-zinc-500 mb-1">Risk</div>
                  <span
                    className={`text-[14px] font-medium ${
                      scenario.outcome.risk_level === 'low'
                        ? 'text-emerald-600'
                        : scenario.outcome.risk_level === 'medium'
                          ? 'text-amber-600'
                          : 'text-red-600'
                    }`}
                  >
                    {scenario.outcome.risk_level === 'low'
                      ? 'Low'
                      : scenario.outcome.risk_level === 'medium'
                        ? 'Medium'
                        : 'High'}
                  </span>
                </div>
              </div>

              {/* Description */}
              <div className="text-[16px] font-normal text-zinc-900 leading-relaxed">
                {scenario.description}
              </div>

              {/* Assumptions */}
              {scenario.outcome?.key_assumptions && scenario.outcome.key_assumptions.length > 0 && (
                <div className="space-y-1.5">
                  {scenario.outcome.key_assumptions.map((assumption, idx) => (
                    <div
                      key={idx}
                      className="text-[14px] font-normal text-zinc-600 leading-relaxed"
                    >
                      {assumption}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )
      })}

      {/* Analysis Section */}
      <div className="w-full mb-8 last:mb-0 animate-in fade-in slide-in-from-bottom-2 duration-300">
        <div className="flex items-center gap-2 mb-4">
          <span className="text-[11px] font-medium text-zinc-500">Analysis</span>
        </div>

        <div className="flex flex-col md:flex-row gap-x-12 gap-y-6">
          {decision_metrics.crossover_point && (
            <div className="shrink-0">
              <div className="text-[11px] text-zinc-500 mb-1">Crossover</div>
              <div className="text-[14px] font-normal text-zinc-900">
                {decision_metrics.crossover_point}
              </div>
            </div>
          )}

          {decision_metrics.break_even_horizon && (
            <div className="shrink-0">
              <div className="text-[11px] text-zinc-500 mb-1">Break-even</div>
              <div className="text-[14px] font-normal text-zinc-900">
                {decision_metrics.break_even_horizon}
              </div>
            </div>
          )}

          <div className="shrink-0">
            <div className="text-[11px] text-zinc-500 mb-1">Confidence</div>
            <div className="text-[14px] font-normal text-zinc-900 tabular-nums">
              {decision_metrics.confidence_level}%
            </div>
          </div>
        </div>
      </div>

      {/* Sensitivity Section */}
      {sensitivity_analysis && sensitivity_analysis.length > 0 && (
        <div className="w-full mb-8 last:mb-0 animate-in fade-in slide-in-from-bottom-2 duration-300">
          <div className="flex items-center gap-2 mb-4">
            <span className="text-[11px] font-medium text-zinc-500">Sensitivity</span>
          </div>

          <div className="flex flex-col gap-3">
            {sensitivity_analysis.map((analysis, idx) => (
              <div key={idx} className="text-[14px] font-normal text-zinc-900 leading-relaxed">
                {analysis.variable}
                <span className="text-zinc-500 ml-2">— {analysis.impact_statement}</span>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  )
}

export default SimulationMatrixCard
