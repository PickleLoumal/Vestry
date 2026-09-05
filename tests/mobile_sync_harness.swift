// Command-line integration harness; links the same models and services as iOS.
// Requires the isolated TLS fixture described in docs/architecture/mobile-sync.md.
import Foundation
import SwiftData

@main
struct MobileSyncHarness {
    @MainActor
    static func main() async throws {
        let directory = URL(fileURLWithPath: CommandLine.arguments[1])
        let pairingText = try String(contentsOf: directory.appending(path: "pairing.json"), encoding: .utf8)
        let schema = Schema([CapturedTransaction.self, AccountSnapshot.self, CategorySnapshot.self,
                             TagSnapshot.self, LedgerSnapshot.self])
        let container = try ModelContainer(for: schema, configurations: [ModelConfiguration(isStoredInMemoryOnly: true)])
        let context = container.mainContext
        var persisted: VestryCredentials?
        let coordinator = SyncCoordinator(credentials: nil, persistCredentials: { persisted = $0 })
        try await coordinator.bind(pairingText: pairingText, context: context)
        guard let credentials = persisted else { fatalError("Binding did not persist") }
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let categories = try context.fetch(FetchDescriptor<CategorySnapshot>())
        let tags = try context.fetch(FetchDescriptor<TagSnapshot>())
        precondition(accounts.count == 1)
        precondition(accounts[0].cardLast4 == "4821")
        precondition(categories.count == 2 && categories.contains { $0.parentID != nil })
        precondition(tags.contains { $0.name == "Client Test" && !$0.isBusiness })
        let account = accounts[0]
        let category = categories.first { $0.isLeaf }!
        let transaction = CapturedTransaction(kind: .expense, amountMinorUnits: 8010, currencyCode: "HKD",
            descriptionText: "Synthetic mobile request", transactionDate: .now, sourceAccountID: account.id,
            sourceAccountName: account.name, categoryID: category.id, businessTag: "Daily Expenses")
        transaction.additionalTags = ["Client Test"]
        context.insert(transaction)
        try context.save()
        await coordinator.synchronize(context: context)
        // The fixture commits POST then deliberately drops its acknowledgement.
        precondition(transaction.syncState == .queued && transaction.pendingOperationData != nil)
        let exactFirstRequest = transaction.pendingOperationData
        transaction.descriptionText = "Edited while acknowledgement was lost"
        transaction.markChanged()
        try context.save()
        await coordinator.synchronize(context: context)
        precondition(transaction.remoteTransactionID != nil)
        precondition(transaction.syncState == .queued)
        precondition(transaction.pendingOperationData == nil)
        await coordinator.synchronize(context: context)
        precondition(transaction.syncState == .posted && transaction.remoteJournalEntryID != nil)
        precondition(exactFirstRequest != nil)

        // Verify foreground polling picks up a committed computer-side rename.
        try Data().write(to: directory.appending(path: "change-request"))
        let foreground = Task { await coordinator.runForegroundSync(context: context) }
        for _ in 0..<40 {
            if category.name == "Updated Dining" { break }
            try await Task.sleep(for: .milliseconds(250))
        }
        foreground.cancel()
        await foreground.value
        precondition(category.name == "Updated Dining")

        var wrongPin = credentials
        wrongPin.certificateSHA256 = String(repeating: "0", count: 64)
        do {
            let _: ReferenceSnapshot = try await VestryAPIClient.shared.send("/sync/reference", method: "GET", credentials: wrongPin)
            fatalError("Untrusted computer certificate was accepted")
        } catch { }
        let confirmedJournalID = transaction.remoteJournalEntryID!
        transaction.remoteJournalEntryID = UUID().uuidString
        transaction.markChanged()
        try context.save()
        await coordinator.synchronize(context: context)
        precondition(transaction.syncState == .conflict)

        let offline = CapturedTransaction(kind: .expense, amountMinorUnits: 120, currencyCode: "HKD",
            descriptionText: "Offline synthetic request", transactionDate: .now, sourceAccountID: account.id,
            sourceAccountName: account.name)
        context.insert(offline)
        try context.save()
        let unavailable = VestryCredentials(baseURL: URL(string: "https://localhost:18644")!,
            accessToken: credentials.accessToken, accountEmail: "Offline test",
            certificateSHA256: credentials.certificateSHA256, ledgerID: credentials.ledgerID, actor: credentials.actor)
        await SyncCoordinator(credentials: unavailable, persistCredentials: { _ in }).synchronize(context: context)
        precondition(offline.syncState == .queued && offline.remoteTransactionID == nil)

        let localLedger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first!
        let empty: [String: Any] = ["ledger_id": localLedger.id, "actor": credentials.actor!,
            "revision": localLedger.revision + 1, "unchanged": false,
            "ledger": ["id": localLedger.id, "name": localLedger.name, "reporting_currency": localLedger.reportingCurrency],
            "timezone": localLedger.timezone, "accounts": [], "categories": [], "tags": [],
            "currencies": try JSONSerialization.jsonObject(with: localLedger.currenciesJSON)]
        try ReferenceDataService.apply(JSONDecoder().decode(ReferenceSnapshot.self,
            from: JSONSerialization.data(withJSONObject: empty)), context: context)
        precondition(account.isArchived && categories.allSatisfy { $0.isArchived })
        precondition(tags.allSatisfy { $0.isArchived })
        precondition(transaction.sourceAccountID == account.id && transaction.categoryID == category.id)

        let result: [String: String] = ["result": "passed", "remote_id": transaction.remoteTransactionID!,
            "journal_id": confirmedJournalID, "ledger_id": credentials.ledgerID!]
        try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]).write(to: directory.appending(path: "swift-result.json"))
        print("PASS: TLS pairing, reference graph and custom tags, lost-response replay, edit preservation, foreground refresh, certificate rejection, stale-write conflict, offline queue and deletion propagation")
    }
}
