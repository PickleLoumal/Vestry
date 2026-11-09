import Foundation
import SwiftData

/// Account-facing legs of the local transaction aggregate. Replaced atomically
/// with its header on edits; screens never reconstruct balances from a list.
@Model
final class LocalPosting {
    @Attribute(.unique) var id: String
    var transactionID: UUID
    var accountID: String
    var ledgerID: String
    var amountText: String
    var occurredAt: Date

    init(transaction: CapturedTransaction, accountID: String, amount: Decimal, ledgerID: String) {
        id = "\(transaction.captureID.uuidString):\(accountID)"
        transactionID = transaction.captureID
        self.accountID = accountID
        self.ledgerID = ledgerID
        amountText = NSDecimalNumber(decimal: amount).stringValue
        occurredAt = transaction.transactionDate
    }

    var amount: Decimal { Decimal(string: amountText, locale: Locale(identifier: "en_US_POSIX"))! }
}

@Model
final class MonthlyBudget {
    @Attribute(.unique) var id: String
    var ledgerID: String
    var month: String
    var categoryID: String?
    var amountText: String
    var currencyCode: String
    var updatedAt: Date

    init(ledgerID: String, month: String, categoryID: String?, amount: Decimal, currencyCode: String) {
        id = "\(ledgerID):\(month):\(categoryID ?? "total")"
        self.ledgerID = ledgerID
        self.month = month
        self.categoryID = categoryID
        amountText = NSDecimalNumber(decimal: amount).stringValue
        self.currencyCode = currencyCode
        updatedAt = .now
    }

    var amount: Decimal { Decimal(string: amountText, locale: Locale(identifier: "en_US_POSIX"))! }
}
