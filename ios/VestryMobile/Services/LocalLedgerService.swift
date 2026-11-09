import Foundation
import SwiftData

@MainActor
enum LocalLedgerService {
    static let currencies = ["HKD", "CNY", "USD", "EUR", "GBP", "JPY", "SGD", "AUD", "CAD", "CHF"]

    static func ledger(in context: ModelContext) throws -> LedgerSnapshot? {
        try context.fetch(FetchDescriptor<LedgerSnapshot>()).first
    }

    static func prepare(context: ModelContext, hasComputerBinding: Bool) throws {
        guard try ledger(in: context) == nil, !hasComputerBinding else { return }
        let ledger = LedgerSnapshot(id: UUID().uuidString.lowercased(), name: "我的账本",
            reportingCurrency: "HKD", timezone: TimeZone.current.identifier,
            revision: 0, currenciesJSON: Data("[]".utf8))
        ledger.originRaw = "local"
        context.insert(ledger)
        let categories: [(String, TransactionKind, String)] = [
            ("餐饮", .expense, "fork.knife"), ("购物", .expense, "bag"),
            ("交通", .expense, "tram"), ("居住", .expense, "house"),
            ("娱乐", .expense, "sparkles"), ("健康", .expense, "heart"),
            ("旅行", .expense, "airplane"), ("其他", .expense, "ellipsis"),
            ("工资", .income, "briefcase"), ("其他收入", .income, "arrow.down.left"),
        ]
        for (index, item) in categories.enumerated() {
            context.insert(CategorySnapshot(id: UUID().uuidString.lowercased(), name: item.0,
                fullPath: item.0, kind: item.1, symbolName: item.2, sortOrder: index))
        }
        try context.save()
    }

    /// Called by the existing capture command before its one ModelContext.save.
    static func stagePostings(for transaction: CapturedTransaction, context: ModelContext) throws {
        guard let ledger = try ledger(in: context), ledger.isIndependent else { return }
        let id = transaction.captureID
        let old = try context.fetch(FetchDescriptor<LocalPosting>(predicate: #Predicate { $0.transactionID == id }))
        transaction.remoteLedgerID = ledger.id
        transaction.syncState = .local
        ledger.revision += 1
        guard !transaction.isTombstoned, let source = transaction.sourceAccountID else {
            old.forEach(context.delete)
            return
        }
        let amount = transaction.decimalAmount
        var legs = [source: transaction.kind == .income ? amount : -amount]
        if transaction.kind == .transfer, let destination = transaction.destinationAccountID {
            legs[destination] = amount
        }
        for posting in old {
            if let amount = legs.removeValue(forKey: posting.accountID) {
                posting.amountText = NSDecimalNumber(decimal: amount).stringValue
                posting.occurredAt = transaction.transactionDate
            } else { context.delete(posting) }
        }
        for (accountID, amount) in legs {
            context.insert(LocalPosting(transaction: transaction, accountID: accountID, amount: amount, ledgerID: ledger.id))
        }
    }

    static func delete(_ transaction: CapturedTransaction, context: ModelContext) throws {
        do {
            transaction.isTombstoned = true
            transaction.markChanged()
            try stagePostings(for: transaction, context: context)
            try context.save()
        } catch { context.rollback(); throw error }
    }

    static func saveAccount(_ account: AccountSnapshot?, name: String, currency: String,
                            type: String, opening: String, asOf: Date?, context: ModelContext) throws {
        guard let ledger = try ledger(in: context), ledger.isIndependent else {
            throw Failure.message("此账户请在电脑上编辑")
        }
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { throw Failure.message("请输入账户名称") }
        let amount = try parseAmount(opening, currency: currency, positive: false)
        if let account, account.currencyCode != currency {
            let accountID = account.id
            let count = try context.fetchCount(FetchDescriptor<LocalPosting>(predicate: #Predicate { $0.accountID == accountID }))
            guard count == 0 else { throw Failure.message("已有流水的账户不能更改币种") }
        }
        let value = account ?? AccountSnapshot(id: UUID().uuidString.lowercased(), name: name,
            currencyCode: currency, symbolName: type == "liability" ? "creditcard" : "banknote")
        if account == nil { context.insert(value) }
        value.name = name
        value.currencyCode = currency
        value.accountType = type
        value.symbolName = type == "liability" ? "creditcard" : "banknote"
        value.openingBalanceText = NSDecimalNumber(decimal: amount).stringValue
        value.openingBalanceAsOf = asOf
        let accountID = value.id
        let references = try context.fetch(FetchDescriptor<CapturedTransaction>(predicate: #Predicate {
            $0.sourceAccountID == accountID || $0.destinationAccountID == accountID
        }))
        for transaction in references {
            if transaction.sourceAccountID == accountID { transaction.sourceAccountName = value.displayName }
            if transaction.destinationAccountID == accountID { transaction.destinationAccountName = value.displayName }
        }
        do { try context.save() } catch { context.rollback(); throw error }
    }

    static func parseAmount(_ text: String, currency: String, positive: Bool = true) throws -> Decimal {
        let text = text.replacingOccurrences(of: ",", with: "").trimmingCharacters(in: .whitespacesAndNewlines)
        let scale = currency == "JPY" ? 0 : 2
        guard currencies.contains(currency),
              text.range(of: "^-?[0-9]+(?:\\.[0-9]{1,\(max(1, scale))})?$", options: .regularExpression) != nil,
              let amount = Decimal(string: text, locale: Locale(identifier: "en_US_POSIX")),
              abs(amount) <= Decimal(Int64.max) / 100,
              (!positive || amount > 0), (scale != 0 || amount == Decimal(NSDecimalNumber(decimal: amount).int64Value)) else {
            throw Failure.message(currency == "JPY" ? "请输入整数金额" : "请输入有效金额，最多两位小数")
        }
        return amount
    }

    static func calendar(_ ledger: LedgerSnapshot) -> Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: ledger.timezone) ?? .current
        return calendar
    }

    static func monthKey(_ date: Date, ledger: LedgerSnapshot) -> String {
        let parts = calendar(ledger).dateComponents([.year, .month], from: date)
        return String(format: "%04d-%02d", parts.year!, parts.month!)
    }

    static func balance(_ account: AccountSnapshot, postings: [LocalPosting], ledger: LedgerSnapshot,
                        asOf: Date = .now) -> Decimal? {
        if !ledger.isIndependent {
            return account.detailsJSON.flatMap { try? JSONDecoder().decode(ReferenceSnapshot.Account.self, from: $0).currentBalance }
        }
        let calendar = calendar(ledger)
        let end = calendar.startOfDay(for: asOf)
        let openingDate = account.openingBalanceAsOf.map { calendar.startOfDay(for: $0) }
        if let openingDate, openingDate > end { return nil }
        let opening = Decimal(string: account.openingBalanceText, locale: Locale(identifier: "en_US_POSIX")) ?? 0
        return postings.lazy.filter {
            $0.ledgerID == ledger.id && $0.accountID == account.id &&
            calendar.startOfDay(for: $0.occurredAt) <= end &&
            (openingDate == nil || calendar.startOfDay(for: $0.occurredAt) > openingDate!)
        }.reduce(opening) { $0 + $1.amount }
    }

    static func saveBudget(month: String, categoryID: String?, amount: String,
                           context: ModelContext) throws {
        guard let ledger = try ledger(in: context), ledger.isIndependent else {
            throw Failure.message("请在电脑上编辑此账本的预算")
        }
        let value = try parseAmount(amount, currency: ledger.reportingCurrency)
        let key = "\(ledger.id):\(month):\(categoryID ?? "total")"
        let existing = try context.fetch(FetchDescriptor<MonthlyBudget>(predicate: #Predicate { $0.id == key })).first
        if let existing {
            existing.amountText = NSDecimalNumber(decimal: value).stringValue
            existing.updatedAt = .now
        } else {
            context.insert(MonthlyBudget(ledgerID: ledger.id, month: month, categoryID: categoryID,
                amount: value, currencyCode: ledger.reportingCurrency))
        }
        do { try context.save() } catch { context.rollback(); throw error }
    }

    struct Spending {
        var amount: Decimal = 0
        var excludedCurrencies: Set<String> = []
    }

    static func spending(month: String, categoryID: String?, transactions: [CapturedTransaction],
                         categories: [CategorySnapshot], ledger: LedgerSnapshot) -> Spending {
        var ids = Set(categoryID.map { [$0] } ?? [])
        if categoryID != nil {
            var previous = -1
            while previous != ids.count {
                previous = ids.count
                for category in categories where category.parentID.map(ids.contains) == true { ids.insert(category.id) }
            }
        }
        var result = Spending()
        for transaction in transactions where !transaction.isTombstoned && transaction.kind == .expense &&
            transaction.remoteLedgerID == ledger.id && monthKey(transaction.transactionDate, ledger: ledger) == month {
            if categoryID != nil && transaction.categoryID.map(ids.contains) != true { continue }
            if let data = transaction.remotePayloadData,
               let remote = try? JSONDecoder().decode(SyncedTransaction.self, from: data), remote.excludeFromBudget { continue }
            guard transaction.currencyCode == ledger.reportingCurrency else {
                result.excludedCurrencies.insert(transaction.currencyCode); continue
            }
            result.amount += transaction.decimalAmount
        }
        return result
    }

    enum Failure: LocalizedError {
        case message(String)
        var errorDescription: String? { if case let .message(message) = self { message } else { nil } }
    }
}
