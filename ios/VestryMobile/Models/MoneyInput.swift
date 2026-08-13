import Foundation

struct MoneyInput: Equatable {
    static func minorUnits(from text: String) -> Int64? {
        let normalized = text
            .replacingOccurrences(of: ",", with: "")
            .replacingOccurrences(of: "，", with: "")
            .replacingOccurrences(of: "。", with: ".")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalized.isEmpty,
              let decimal = Decimal(string: normalized, locale: Locale(identifier: "en_US_POSIX")),
              decimal > 0
        else { return nil }

        var source = decimal
        var rounded = Decimal()
        NSDecimalRound(&rounded, &source, 2, .bankers)
        let minorUnits = rounded * 100
        guard minorUnits >= 1, minorUnits <= Decimal(Int64.max) else { return nil }
        return NSDecimalNumber(decimal: minorUnits).int64Value
    }

    static func text(from minorUnits: Int64) -> String {
        let decimal = Decimal(minorUnits) / 100
        return NSDecimalNumber(decimal: decimal).stringValue
    }

    static func formatted(minorUnits: Int64, currencyCode: String) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencyCode = currencyCode
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 2
        return formatter.string(from: NSDecimalNumber(decimal: Decimal(minorUnits) / 100))
            ?? "\(currencyCode) \(text(from: minorUnits))"
    }
}
