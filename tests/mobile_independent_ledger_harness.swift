import Foundation
import SwiftData

@main
struct MobileIndependentLedgerHarness {
    enum Failure: Error { case expectedRejection }

    @MainActor
    static func rejects(_ operation: () throws -> Void) throws {
        do {
            try operation()
        } catch {
            return
        }
        throw Failure.expectedRejection
    }

    @MainActor
    static func main() throws {
        precondition(MoneyInput.formatted(Decimal(Int64.max) / 100, currency: "HKD") == "92,233,720,368,547,758.07")
        precondition(MoneyInput.formatted(-125, currency: "JPY") == "-125")
        precondition(MoneyInput.formatted(Decimal(string: "0.0051")!, currency: "USD") == "0.0051")
        let directory = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appending(path: "ledger.store")
        let posted = try exerciseLedger(url: url)
        try checkReopened(url: url, expected: posted)
        try checkPairing()
        try checkUpgrade(url: URL(fileURLWithPath: CommandLine.arguments[1]))
        print("PASS: local accounts, postings, exact balances, dated openings, currency precision, ledger dates, budgets, deletion, archive, persisted reopen and pairing")
    }

    @MainActor
    static func exerciseLedger(url: URL) throws -> UUID {
        let container = try ModelContainer(for: IndependentLedger.schema,
            configurations: [ModelConfiguration(url: url)])
        let context = container.mainContext
        let ledger = try IndependentLedger.create(currency: "HKD", timezone: "Asia/Hong_Kong", context: context)
        let october1 = ISO8601DateFormatter().date(from: "2026-09-30T16:00:00Z")!
        let lastSeptember = october1.addingTimeInterval(-1)
        let october2 = october1.addingTimeInterval(86_400)
        let cash = try IndependentLedger.saveAccount(name: "Cash", currency: "HKD", openingCents: 12_345,
            openingDate: lastSeptember, context: context)
        let card = try IndependentLedger.saveAccount(name: "Card", currency: "HKD", openingCents: nil,
            openingDate: nil, context: context)
        let yen = try IndependentLedger.saveAccount(name: "Yen", currency: "JPY", openingCents: nil,
            openingDate: nil, context: context)
        let category = try context.fetch(FetchDescriptor<CategorySnapshot>()).first { $0.kind == .expense }!
        let form = CaptureViewModel()

        func write(_ kind: TransactionKind, _ amount: String, _ source: AccountSnapshot, on day: Date,
                   to destination: AccountSnapshot? = nil, editing: CapturedTransaction? = nil) throws -> CapturedTransaction {
            form.draft = TransactionDraft(kind: kind, amountText: amount, currencyCode: source.currencyCode,
                descriptionText: "Lunch", transactionDate: day, sourceAccountID: source.id,
                destinationAccountID: destination?.id, categoryID: kind == .expense ? category.id : nil)
            return try form.save(transaction: editing, context: context,
                accounts: [cash, card, yen], categories: [category])
        }
        func balance(_ account: AccountSnapshot, _ day: Date? = nil) throws -> Decimal? {
            IndependentLedger.balance(account: account, postings: try context.fetch(FetchDescriptor<LocalPosting>()),
                on: day ?? october2, ledger: ledger)
        }
        _ = try write(.expense, "20", cash, on: lastSeptember)
        _ = try write(.income, "2.55", cash, on: october1)
        let lunch = try write(.expense, "5.10", cash, on: october1)
        _ = try write(.expense, "500", yen, on: october1)
        let transfer = try write(.transfer, "50", cash, on: october1, to: card)
        try rejects { _ = try write(.expense, "0.50", yen, on: october2) }
        try rejects { _ = try write(.transfer, "10", cash, on: october2, to: yen) }
        try rejects { _ = try write(.transfer, "10", cash, on: october2, to: cash) }
        precondition(lunch.syncState == .local)
        let firstBalance = try balance(cash), firstCard = try balance(card)
        precondition(firstBalance == Decimal(string: "70.90") && firstCard == 50)
        let openingBalance = try balance(cash, lastSeptember)
        let earlierBalance = try balance(cash, lastSeptember.addingTimeInterval(-86_400))
        precondition(openingBalance == Decimal(string: "123.45") && earlierBalance == nil)
        _ = try write(.transfer, "9.99", card, on: october2, to: cash, editing: transfer)
        let editedCash = try balance(cash), editedCard = try balance(card)
        precondition(editedCash == Decimal(string: "130.89") && editedCard == Decimal(string: "-9.99"))
        try IndependentLedger.delete(transfer, context: context)
        let endCash = try balance(cash), endCard = try balance(card)
        precondition(endCash == Decimal(string: "120.90") && endCard == 0)
        _ = try IndependentLedger.saveAccount(cash, name: "Wallet", currency: "HKD", openingCents: 12_345,
            openingDate: lastSeptember, context: context)
        precondition(lunch.sourceAccountName == "Wallet")
        _ = try IndependentLedger.saveBudget(for: october1, categoryID: nil, limitCents: 10_000, context: context)
        let revised = try IndependentLedger.saveBudget(for: october1, categoryID: nil, limitCents: 5_000, context: context)
        _ = try IndependentLedger.saveBudget(for: october1, categoryID: category.id, limitCents: 500, context: context)
        let budgetCount = try context.fetchCount(FetchDescriptor<MonthlyBudget>())
        precondition(budgetCount == 2 && revised.limitCents == 5_000)
        let transactions = try context.fetch(FetchDescriptor<CapturedTransaction>())
        for selection in [nil, category.id] {
            let spent = IndependentLedger.spending(month: "2026-10", categoryID: selection,
                transactions: transactions, ledger: ledger)
            precondition(spent.amount == Decimal(string: "5.10") && spent.excludedCurrencies == ["JPY"])
        }
        try IndependentLedger.archiveAccount(cash, context: context)
        try rejects { _ = try write(.income, "12", cash, on: october2) }
        try rejects { try IndependentLedger.requireUnused(context: context) }
        precondition(MoneyInput.signedCents(from: "-100.01", currency: "HKD") == -10_001)
        precondition(MoneyInput.signedCents(from: "0", currency: "JPY") == 0)
        precondition(MoneyInput.signedCents(from: "1.01", currency: "JPY") == nil)
        return lunch.captureID
    }

    @MainActor
    static func checkReopened(url: URL, expected: UUID) throws {
        let container = try ModelContainer(for: IndependentLedger.schema,
            configurations: [ModelConfiguration(url: url)])
        let context = container.mainContext
        let ledger = try IndependentLedger.requireIndependent(context: context)
        let rows = try context.fetch(FetchDescriptor<CapturedTransaction>())
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let postings = try context.fetch(FetchDescriptor<LocalPosting>())
        let budgets = try context.fetch(FetchDescriptor<MonthlyBudget>())
        precondition(ledger.timezone == "Asia/Hong_Kong" && rows.contains { $0.captureID == expected })
        precondition(accounts.contains { $0.name == "Wallet" && $0.isArchived })
        precondition(postings.count == 4 && budgets.count == 2)
    }

    @MainActor
    static func checkUpgrade(url: URL) throws {
        let container = try ModelContainer(for: IndependentLedger.schema,
            configurations: [ModelConfiguration(url: url)])
        let context = container.mainContext
        let ledgers = try context.fetch(FetchDescriptor<LedgerSnapshot>())
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let rows = try context.fetch(FetchDescriptor<CapturedTransaction>())
        let postingCount = try context.fetchCount(FetchDescriptor<LocalPosting>())
        precondition(ledgers.count == 1 && ledgers[0].id == "desktop" && !ledgers[0].isIndependent)
        precondition(accounts.count == 1 && accounts[0].name == "Existing" && accounts[0].openingBalanceDate == nil)
        precondition(rows.count == 1 && rows[0].syncState == .queued && rows[0].pendingOperationData == Data("frozen request".utf8))
        precondition(postingCount == 0)
        try rejects { _ = try IndependentLedger.create(currency: "HKD", timezone: "UTC", context: context) }
    }

    @MainActor
    static func checkPairing() throws {
        let remoteID = UUID().uuidString
        let snapshot = ReferenceSnapshot(ledgerID: remoteID, actor: "test", revision: 1, unchanged: false,
            ledger: .init(id: remoteID, name: "Computer", reportingCurrency: "HKD"), timezone: "Asia/Hong_Kong",
            accounts: [], categories: [], tags: [], currencies: [.init(code: "HKD", minorUnits: 2)])
        for prior in ["empty", "account", "budget", "transaction"] {
            let db = try ModelContainer(for: IndependentLedger.schema,
                configurations: [ModelConfiguration(isStoredInMemoryOnly: true)])
            let context = db.mainContext
            let local = try IndependentLedger.create(currency: "HKD", timezone: "Asia/Hong_Kong", context: context)
            switch prior {
            case "account":
                _ = try IndependentLedger.saveAccount(name: "Kept", currency: "HKD", openingCents: nil,
                    openingDate: nil, context: context)
            case "budget":
                _ = try IndependentLedger.saveBudget(for: .now, categoryID: nil, limitCents: 0, context: context)
            case "transaction":
                context.insert(CapturedTransaction(kind: .expense, amountMinorUnits: 100, currencyCode: "HKD",
                    descriptionText: "Existing row", transactionDate: .now, sourceAccountID: nil, sourceAccountName: "Kept"))
                try context.save()
            default: break
            }
            if prior == "empty" {
                try ReferenceDataService.apply(snapshot, context: context)
                let ledgers = try context.fetch(FetchDescriptor<LedgerSnapshot>())
                precondition(ledgers.count == 1 && ledgers.first?.id == remoteID && ledgers.first?.isIndependent == false)
            } else {
                try rejects { try ReferenceDataService.apply(snapshot, context: context) }
                let retained = try IndependentLedger.requireIndependent(context: context)
                precondition(retained.id == local.id)
            }
        }
    }
}
