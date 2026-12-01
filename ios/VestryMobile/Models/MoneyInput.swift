import Foundation

struct MoneyInput: Equatable {
    static func groupedEditingText(_ text: String) -> String {
        let normalized = text
            .replacingOccurrences(of: ",", with: "")
            .replacingOccurrences(of: "，", with: "")
            .replacingOccurrences(of: "。", with: ".")
        guard !normalized.isEmpty else { return "" }

        let parts = normalized.split(separator: ".", maxSplits: 1, omittingEmptySubsequences: false)
        let integerDigits = parts.first.map { $0.filter(\.isNumber) } ?? ""
        let significantDigits = integerDigits.drop(while: { $0 == "0" })
        let integer = significantDigits.isEmpty ? "0" : String(significantDigits)
        let groupedInteger = String(
            integer.reversed().enumerated().flatMap { offset, character in
                offset > 0 && offset.isMultiple(of: 3) ? [",", character] : [character]
            }.reversed()
        )

        guard parts.count == 2 else { return groupedInteger }
        let fraction = parts[1].filter(\.isNumber).prefix(2)
        return "\(groupedInteger).\(fraction)"
    }

    static func minorUnits(from text: String) -> Int64? {
        let normalized = text
            .replacingOccurrences(of: ",", with: "")
            .replacingOccurrences(of: "，", with: "")
            .replacingOccurrences(of: "。", with: ".")
            .trimmingCharacters(in: .whitespacesAndNewlines)
        guard !normalized.isEmpty,
              normalized.range(of: "^[0-9]+(?:\\.[0-9]{1,2})?$", options: .regularExpression) != nil,
              let decimal = Decimal(string: normalized, locale: Locale(identifier: "en_US_POSIX")),
              decimal > 0
        else { return nil }

        let minorUnits = decimal * 100
        guard minorUnits >= 1, minorUnits <= Decimal(Int64.max) else { return nil }
        return NSDecimalNumber(decimal: minorUnits).int64Value
    }

    /// Exact signed account/budget input; transaction amounts use the positive-only parser.
    static func signedCents(from text: String, currency: String) -> Int64? {
        let value = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let magnitude = value.hasPrefix("-") ? String(value.dropFirst()) : value
        if magnitude.range(of: "^0+(?:[.]0{1,2})?$", options: .regularExpression) != nil { return 0 }
        guard let cents = minorUnits(from: magnitude), currency != "JPY" || cents % 100 == 0 else { return nil }
        return value.hasPrefix("-") ? -cents : cents
    }

    static func text(from minorUnits: Int64) -> String {
        let decimal = Decimal(minorUnits) / 100
        return NSDecimalNumber(decimal: decimal).stringValue
    }

    static func editingText(from minorUnits: Int64) -> String {
        groupedEditingText(text(from: minorUnits))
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
