import Foundation

struct TransactionDraft {
    var kind: TransactionKind = .expense
    var amountText = ""
    var currencyCode = "HKD"
    var descriptionText = ""
    var transactionDate = Date.now
    var sourceAccountID: String?
    var destinationAccountID: String?
    var categoryID: String?
    var businessTag: String?
    var note = ""
    var receiptImageData: Data?
    var receiptFilename: String?

    var amountMinorUnits: Int64? {
        MoneyInput.minorUnits(from: amountText)
    }

    var isValid: Bool {
        guard amountMinorUnits != nil,
              !descriptionText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              sourceAccountID != nil
        else { return false }
        if kind == .transfer {
            return destinationAccountID != nil && destinationAccountID != sourceAccountID
        }
        return true
    }
}
