/**
 * SDUI Widget Types
 *
 * Re-exports from codegen-generated types for widget components.
 * Source: vestry/presentation/schemas/widgets.py -> Orval -> TypeScript
 */

// Re-export all widget types from codegen
export type {
  StatCardWidget,
  PieChartWidget,
  BarChartWidget,
  LineChartWidget,
  TableWidget,
  MarkdownWidget,
  TacticalOptionsWidget,
  SystemErrorWidget,
  OnboardingWidget,
  WarningBannerWidget,
  Section,
  SectionLayout,
  WidgetResponse,
  SectionWidgetsItem,
} from '@/shared/api/generated/model'

// Union type for all widgets (for runtime discrimination)
import type {
  StatCardWidget,
  PieChartWidget,
  BarChartWidget,
  LineChartWidget,
  TableWidget,
  MarkdownWidget,
  TacticalOptionsWidget,
  SystemErrorWidget,
  OnboardingWidget,
  WarningBannerWidget,
} from '@/shared/api/generated/model'

export type AnyWidget =
  | StatCardWidget
  | PieChartWidget
  | BarChartWidget
  | LineChartWidget
  | TableWidget
  | MarkdownWidget
  | TacticalOptionsWidget
  | SystemErrorWidget
  | OnboardingWidget
  | WarningBannerWidget

/**
 * Type guard helpers for widget discrimination
 */
export const isStatCard = (w: unknown): w is StatCardWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'stat_card'

export const isPieChart = (w: unknown): w is PieChartWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'pie_chart'

export const isBarChart = (w: unknown): w is BarChartWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'bar_chart'

export const isLineChart = (w: unknown): w is LineChartWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'line_chart'

export const isTable = (w: unknown): w is TableWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'table'

export const isMarkdown = (w: unknown): w is MarkdownWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'markdown'

export const isTacticalOptions = (w: unknown): w is TacticalOptionsWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'tactical_options'

export const isSystemError = (w: unknown): w is SystemErrorWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'system_error'

export const isOnboarding = (w: unknown): w is OnboardingWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'onboarding'

export const isWarningBanner = (w: unknown): w is WarningBannerWidget =>
  typeof w === 'object' && w !== null && 'widget' in w && (w as Record<string, unknown>).widget === 'warning_banner'

export const isSection = (w: unknown): w is Section =>
  typeof w === 'object' && w !== null && 'widgets' in w && !('widget' in w)

// Re-import Section for the isSection type guard
import type { Section } from '@/shared/api/generated/model'
