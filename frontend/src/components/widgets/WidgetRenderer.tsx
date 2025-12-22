import React from 'react'
import { StatCard } from './StatCard'
import { PieChart } from './PieChart'
import { BarChart } from './BarChart'
import { LineChart } from './LineChart'
import { Table } from './Table'
import { Markdown } from './Markdown'
import { TacticalOptions } from './TacticalOptions'
import { SystemError } from './SystemError'
import { Onboarding } from './Onboarding'
import { WarningBanner } from './WarningBanner'
import { SourceLinks } from './SourceLinks'
import { Tradeoff } from './Tradeoff'
import { UnknownWidget } from './UnknownWidget'
import { WidgetErrorBoundary } from './WidgetErrorBoundary'
import type { AnyWidget } from './types'

const WIDGET_MAP: Record<string, React.FC<any>> = {
  stat_card: StatCard,
  pie_chart: PieChart,
  bar_chart: BarChart,
  table: Table,
  markdown: Markdown,
  tactical_options: TacticalOptions,
  system_error: SystemError,
  onboarding: Onboarding,
  warning_banner: WarningBanner,
  line_chart: LineChart,
  source_links: SourceLinks,
  tradeoff: Tradeoff,
}

export const WidgetRenderer: React.FC<{ widget: AnyWidget }> = ({ widget }) => {
  const widgetType = widget.widget || 'unknown'
  const Component = WIDGET_MAP[widgetType] || UnknownWidget

  return (
    <WidgetErrorBoundary widget={widget}>
      <Component {...widget} />
    </WidgetErrorBoundary>
  )
}

