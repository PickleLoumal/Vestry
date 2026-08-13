import Foundation

enum BusinessTag: String, CaseIterable, Identifiable, Sendable {
    case fixedExpenses = "Fixed Expenses"
    case dailyExpenses = "Daily Expenses"
    case unexpectedExpenses = "Unexpected Expenses"

    var id: String { rawValue }

    var title: String {
        switch self {
        case .fixedExpenses: "固定支出"
        case .dailyExpenses: "日常开支"
        case .unexpectedExpenses: "意外支出"
        }
    }

    var symbol: String {
        switch self {
        case .fixedExpenses: "calendar.badge.clock"
        case .dailyExpenses: "sun.max"
        case .unexpectedExpenses: "exclamationmark.bubble"
        }
    }
}
