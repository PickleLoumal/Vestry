import Foundation
import SwiftData

private func expect(_ condition: Bool, file: StaticString = #file, line: UInt = #line) {
    precondition(condition, file: file, line: line)
}

@main
struct MobileIndependentHarness {
    @MainActor
    static func main() async throws {
        let directory = FileManager.default.temporaryDirectory.appending(path: "vestry-mobile-test-\(UUID())")
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: directory) }
        let url = directory.appending(path: "Ledger.store")
        let schema = Schema([CapturedTransaction.self, AccountSnapshot.self, CategorySnapshot.self,
            TagSnapshot.self, LedgerSnapshot.self, LocalPosting.self, MonthlyBudget.self])
        let configuration = ModelConfiguration(url: url, cloudKitDatabase: .none)
        let container = try ModelContainer(for: schema, configurations: [configuration])
        let context = container.mainContext
        try LocalLedgerService.prepare(context: context, hasComputerBinding: false)
        try LocalLedgerService.prepare(context: context, hasComputerBinding: false)
        let ledger = try LocalLedgerService.ledger(in: context)!
        ledger.timezone = "Asia/Hong_Kong"
        expect(ledger.isIndependent)
        expect(try context.fetchCount(FetchDescriptor<LedgerSnapshot>()) == 1)
        let categories = try context.fetch(FetchDescriptor<CategorySnapshot>())
        let category = categories.first { $0.kind == .expense }!
        let date = ISO8601DateFormatter().date(from: "2026-11-08T04:00:00Z")!
        try LocalLedgerService.saveAccount(nil, name: "Cash", currency: "HKD", type: "asset", opening: "1000", asOf: nil, context: context)
        try LocalLedgerService.saveAccount(nil, name: "Bank", currency: "HKD", type: "asset", opening: "500", asOf: nil, context: context)
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let cash = accounts.first { $0.name == "Cash" }!, bank = accounts.first { $0.name == "Bank" }!
        let vm = CaptureViewModel()
        func write(_ kind: TransactionKind, _ amount: String, edit: CapturedTransaction? = nil) throws -> CapturedTransaction {
            vm.draft = TransactionDraft(kind: kind, amountText: amount, currencyCode: "HKD", descriptionText: "Test",
                transactionDate: date, sourceAccountID: cash.id, destinationAccountID: kind == .transfer ? bank.id : nil,
                categoryID: kind == .expense ? category.id : nil)
            return try vm.save(transaction: edit, context: context, accounts: accounts, categories: categories)
        }
        func balance(_ account: AccountSnapshot) throws -> Decimal? {
            LocalLedgerService.balance(account, postings: try context.fetch(FetchDescriptor<LocalPosting>()), ledger: ledger, asOf: date)
        }
        let expense = try write(.expense, "80.10")
        expect(expense.syncState == .local)
        expect(try balance(cash) == Decimal(string: "919.90"))
        _ = try write(.expense, "90.20", edit: expense)
        expect(try balance(cash) == Decimal(string: "909.80"))
        expect(try context.fetchCount(FetchDescriptor<LocalPosting>()) == 1)
        let transfer = try write(.transfer, "200")
        expect(try balance(cash) == Decimal(string: "709.80"))
        expect(try balance(bank) == 700)
        _ = try write(.transfer, "250", edit: transfer)
        expect(try balance(bank) == 750)
        try LocalLedgerService.delete(transfer, context: context)
        expect(try balance(cash) == Decimal(string: "909.80"))
        expect(try balance(bank) == 500)
        _ = try write(.income, "100")
        expect(try balance(cash) == Decimal(string: "1009.80"))
        try LocalLedgerService.saveBudget(month: "2026-11", categoryID: nil, amount: "500", context: context)
        try LocalLedgerService.saveBudget(month: "2026-11", categoryID: nil, amount: "600", context: context)
        expect(try context.fetchCount(FetchDescriptor<MonthlyBudget>()) == 1)
        var spending = LocalLedgerService.spending(month: "2026-11", categoryID: nil,
            transactions: try context.fetch(FetchDescriptor<CapturedTransaction>()), categories: categories, ledger: ledger)
        expect(spending.amount == Decimal(string: "90.20"))
        try LocalLedgerService.delete(expense, context: context)
        spending = LocalLedgerService.spending(month: "2026-11", categoryID: nil,
            transactions: try context.fetch(FetchDescriptor<CapturedTransaction>()), categories: categories, ledger: ledger)
        expect(spending.amount == 0)
        expect(try balance(cash) == 1100)
        do {
            try LocalLedgerService.saveAccount(cash, name: "Cash", currency: "USD", type: "asset", opening: "0", asOf: nil, context: context)
            fatalError("Currency mutation with existing postings must fail")
        } catch is LocalLedgerService.Failure { }
        // Dated opening balances are end-of-day snapshots, matching Ledger.
        try LocalLedgerService.saveAccount(cash, name: "Wallet", currency: "HKD", type: "asset", opening: "1200", asOf: date, context: context)
        expect(try balance(cash) == 1200)
        expect(try context.fetch(FetchDescriptor<CapturedTransaction>()).allSatisfy { $0.sourceAccountName == "Wallet" })
        do { _ = try LocalLedgerService.parseAmount("1.25", currency: "JPY"); fatalError("JPY precision") }
        catch is LocalLedgerService.Failure { }
        expect(LocalLedgerService.monthKey(ISO8601DateFormatter().date(from: "2026-10-31T17:00:00Z")!, ledger: ledger) == "2026-11")
        try context.save()
        let reopened = try ModelContainer(for: schema, configurations: [configuration])
        let recovered = ModelContext(reopened)
        expect(try recovered.fetchCount(FetchDescriptor<AccountSnapshot>()) == 2)
        expect(try recovered.fetchCount(FetchDescriptor<LocalPosting>()) == 1)
        expect(try recovered.fetch(FetchDescriptor<MonthlyBudget>()).first!.amount == 600)
        // First pairing may replace only an untouched bootstrap ledger.
        let empty = try ModelContainer(for: schema, configurations: [ModelConfiguration(isStoredInMemoryOnly: true, cloudKitDatabase: .none)])
        try LocalLedgerService.prepare(context: empty.mainContext, hasComputerBinding: false)
        let snapshot = ReferenceSnapshot(ledgerID: "computer-ledger", actor: "test", revision: 1, unchanged: false,
            ledger: .init(id: "computer-ledger", name: "Computer", reportingCurrency: "HKD"), timezone: "Asia/Hong_Kong",
            accounts: [], categories: [], tags: [], currencies: [])
        try ReferenceDataService.apply(snapshot, context: empty.mainContext)
        expect(try LocalLedgerService.ledger(in: empty.mainContext)?.isIndependent == false)
        expect(try empty.mainContext.fetchCount(FetchDescriptor<CategorySnapshot>()) == 0)
        do {
            try ReferenceDataService.apply(snapshot, context: context)
            fatalError("Existing independent finances must not be overwritten by pairing")
        } catch is SyncCoordinator.SyncFailure { }
        expect(try LocalLedgerService.ledger(in: context)?.id == ledger.id)
        print("PASS: local bookkeeping, exact balances, transfer edits, deletion, dated opening, budget spending, timezone, durable reopen, pairing preservation")
    }
}
