import Foundation
import SwiftData

@MainActor
enum IndependentLedger {
    static let currencies = ["HKD", "USD", "CNY", "JPY", "EUR", "GBP", "SGD", "TWD", "CHF", "AUD", "CAD"]
    static let schema = Schema([
        CapturedTransaction.self, AccountSnapshot.self, CategorySnapshot.self, TagSnapshot.self,
        LedgerSnapshot.self, LocalPosting.self, MonthlyBudget.self
    ])

    @discardableResult
    static func create(name: String = "我的账本", currency: String, timezone: String, context: ModelContext) throws -> LedgerSnapshot {
        let name = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty, currencies.contains(currency), TimeZone(identifier: timezone) != nil,
              try context.fetchCount(FetchDescriptor<LedgerSnapshot>()) == 0,
              try context.fetchCount(FetchDescriptor<AccountSnapshot>()) == 0,
              try context.fetchCount(FetchDescriptor<CapturedTransaction>()) == 0 else {
            throw SyncCoordinator.SyncFailure.rejected("本机已有账本，或新账本信息无效")
        }
        let catalog = currencies.map { ReferenceSnapshot.Currency(code: $0, minorUnits: $0 == "JPY" ? 0 : 2) }
        let ledger = LedgerSnapshot(id: UUID().uuidString, name: name, reportingCurrency: currency,
            timezone: timezone, revision: 0, currenciesJSON: try JSONEncoder().encode(catalog))
        ledger.isIndependent = true
        try context.transaction {
            context.insert(ledger)
            for (name, kind) in [("餐饮", TransactionKind.expense), ("交通", .expense), ("购物", .expense),
                                 ("其他支出", .expense), ("工资", .income), ("其他收入", .income)] {
                context.insert(CategorySnapshot(id: UUID().uuidString, name: name, fullPath: name,
                    kind: kind, symbolName: "tag"))
            }
        }
        return ledger
    }

    /// Recheck after fetching the computer snapshot, before replacing its local counterpart.
    static func requireUnused(context: ModelContext) throws {
        guard try context.fetchCount(FetchDescriptor<AccountSnapshot>()) == 0,
              try context.fetchCount(FetchDescriptor<CapturedTransaction>()) == 0,
              try context.fetchCount(FetchDescriptor<MonthlyBudget>()) == 0,
              try context.fetchCount(FetchDescriptor<LocalPosting>()) == 0 else {
            throw SyncCoordinator.SyncFailure.rejected("本机账本已有账户、流水或预算，不能被电脑账本覆盖")
        }
    }

    static func requireIndependent(context: ModelContext) throws -> LedgerSnapshot {
        guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first, ledger.isIndependent else {
            throw SyncCoordinator.SyncFailure.rejected("此操作需要本机独立账本")
        }
        return ledger
    }

    @discardableResult
    static func saveAccount(_ account: AccountSnapshot? = nil, name: String, currency: String,
                            openingCents: Int64?, openingDate: Date?, context: ModelContext) throws -> AccountSnapshot {
        let ledger = try requireIndependent(context: context)
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty, currencies.contains(currency), (openingCents == nil) == (openingDate == nil),
              currency != "JPY" || (openingCents ?? 0) % 100 == 0,
              account == nil || account?.currencyCode == currency else {
            throw SyncCoordinator.SyncFailure.rejected("请核对账户名称、币种与期初余额日期")
        }
        let target = account ?? AccountSnapshot(id: UUID().uuidString, name: trimmed, currencyCode: currency, symbolName: "wallet.bifold")
        try context.transaction {
            if account == nil { context.insert(target) }
            target.name = trimmed
            target.openingBalanceCents = openingCents
            target.openingBalanceDate = openingDate.map { ledger.calendar.startOfDay(for: $0) }
            if account != nil {
                let id = target.id
                let affected = try context.fetch(FetchDescriptor<CapturedTransaction>(predicate: #Predicate {
                    $0.sourceAccountID == id || $0.destinationAccountID == id
                }))
                for row in affected {
                    if row.sourceAccountID == id { row.sourceAccountName = target.displayName }
                    if row.destinationAccountID == id { row.destinationAccountName = target.displayName }
                }
            }
        }
        return target
    }

    static func archiveAccount(_ account: AccountSnapshot, context: ModelContext) throws {
        _ = try requireIndependent(context: context)
        try context.transaction { account.isArchived = true }
    }

    /// The supplied opening balance is a closing observation on that ledger day.
    static func balance(account: AccountSnapshot, postings: [LocalPosting], on date: Date, ledger: LedgerSnapshot) -> Decimal? {
        let day = ledger.calendar.startOfDay(for: date)
        let opening = account.openingBalanceDate.map { ledger.calendar.startOfDay(for: $0) }
        if let opening, day < opening { return nil }
        var cents = Decimal(account.openingBalanceCents ?? 0)
        for posting in postings where posting.accountID == account.id {
            let posted = ledger.calendar.startOfDay(for: posting.date)
            if posted <= day && (opening.map { posted > $0 } ?? true) { cents += Decimal(posting.amountCents) }
        }
        return cents / 100
    }

    /// Caller saves the transaction and these movements together.
    static func replacePostings(for transaction: CapturedTransaction, context: ModelContext) throws {
        let id = transaction.captureID
        for old in try context.fetch(FetchDescriptor<LocalPosting>(predicate: #Predicate { $0.transactionID == id })) {
            context.delete(old)
        }
        guard !transaction.isTombstoned, let source = transaction.sourceAccountID else { return }
        let amount = transaction.amountMinorUnits
        context.insert(LocalPosting(transactionID: id, accountID: source, date: transaction.transactionDate,
            amountCents: transaction.kind == .income ? amount : -amount))
        if transaction.kind == .transfer, let destination = transaction.destinationAccountID {
            context.insert(LocalPosting(transactionID: id, accountID: destination, date: transaction.transactionDate, amountCents: amount))
        }
    }

    static func delete(_ transaction: CapturedTransaction, context: ModelContext) throws {
        _ = try requireIndependent(context: context)
        try context.transaction {
            transaction.isTombstoned = true
            try replacePostings(for: transaction, context: context)
            context.delete(transaction)
        }
    }

    @discardableResult
    static func saveBudget(for date: Date, categoryID: String?, limitCents: Int64, context: ModelContext) throws -> MonthlyBudget {
        let ledger = try requireIndependent(context: context)
        guard limitCents >= 0, ledger.reportingCurrency != "JPY" || limitCents % 100 == 0 else {
            throw SyncCoordinator.SyncFailure.rejected("预算金额无效")
        }
        if let categoryID {
            guard try context.fetch(FetchDescriptor<CategorySnapshot>()).contains(where: {
                $0.id == categoryID && $0.kind == .expense && !$0.isArchived
            }) else { throw SyncCoordinator.SyncFailure.rejected("请选择有效的支出分类") }
        }
        let month = ledger.monthKey(date)
        let key = MonthlyBudget.key(month: month, categoryID: categoryID)
        let existing = try context.fetch(FetchDescriptor<MonthlyBudget>(predicate: #Predicate { $0.budgetKey == key })).first
        let budget = existing ?? MonthlyBudget(month: month, categoryID: categoryID, limitCents: limitCents)
        try context.transaction {
            if existing == nil { context.insert(budget) }
            budget.limitCents = limitCents
        }
        return budget
    }

    static func spending(month: String, categoryID: String?, transactions: [CapturedTransaction],
                         ledger: LedgerSnapshot) -> (amount: Decimal, excludedCurrencies: [String]) {
        var cents: Decimal = 0
        var excluded: Set<String> = []
        for row in transactions where !row.isTombstoned && row.kind == .expense &&
            ledger.monthKey(row.transactionDate) == month && (categoryID == nil || row.categoryID == categoryID) {
            if row.currencyCode == ledger.reportingCurrency { cents += Decimal(row.amountMinorUnits) }
            else { excluded.insert(row.currencyCode) }
        }
        return (cents / 100, excluded.sorted())
    }
}
