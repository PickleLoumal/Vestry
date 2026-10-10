// Data-layer regression harness. No app UI, real account or network writes.
import Foundation
import SwiftData

@main
struct MobileSyncStateHarness {
    @MainActor
    static func main() async throws {
        let schema = Schema([CapturedTransaction.self, AccountSnapshot.self, CategorySnapshot.self,
                             TagSnapshot.self, LedgerSnapshot.self])
        let container = try ModelContainer(for: schema, configurations: [ModelConfiguration(isStoredInMemoryOnly: true)])
        let context = container.mainContext
        let ledger = LedgerSnapshot(id: UUID().uuidString.lowercased(), name: "Test", reportingCurrency: "HKD",
            timezone: "Asia/Hong_Kong", revision: 1, currenciesJSON: Data("[]".utf8))
        let accountID = UUID().uuidString.lowercased()
        context.insert(ledger)
        context.insert(AccountSnapshot(id: accountID, name: "Cash", currencyCode: "HKD", symbolName: "banknote"))
        try context.save()

        func remote(_ id: String, journal: String, description: String, amount: String = "80.1000") -> SyncedTransaction {
            SyncedTransaction(id: id, journalEntryID: journal, idempotencyKey: nil,
                type: .expense, amountDecimal: amount, currency: "HKD", description: description,
                date: "2026-10-10", sourceAccountID: accountID, destinationAccountID: nil, categoryID: nil,
                tags: ["Daily Expenses", "Custom"], entryKind: "expense", sourceType: "transaction",
                excludeFromBudget: false, excludeFromEI: false)
        }
        func apply(_ rows: [SyncedTransaction], deleted: [String] = [], revision: Int64, complete: Bool = true) throws {
            try TransactionSyncService.apply(rows, deletedIDs: deleted, revision: revision,
                complete: complete, ledger: ledger, context: context)
        }
        let id = UUID().uuidString.lowercased(), firstJournal = UUID().uuidString.lowercased()
        let first = remote(id, journal: firstJournal, description: "Desktop entry")
        try apply([first], revision: 2, complete: false)
        precondition(ledger.transactionRevision == nil)
        try apply([first], revision: 2)
        let locals = try context.fetch(FetchDescriptor<CapturedTransaction>())
        precondition(locals.count == 1 && ledger.transactionRevision == 2)
        let local = locals[0]
        precondition(local.amountMinorUnits == 8010 && local.additionalTags == ["Custom"])
        local.note = "Keep my note"
        local.receiptImageData = Data([1, 2, 3])

        let nextJournal = UUID().uuidString.lowercased()
        let changed = remote(id, journal: nextJournal, description: "Computer edit", amount: "90.20")
        try apply([changed], revision: 3)
        precondition(local.descriptionText == "Computer edit" && local.amountMinorUnits == 9020)
        local.descriptionText = "Unsynced phone edit"
        local.markChanged()
        try apply([changed], revision: 4)
        precondition(local.descriptionText == "Unsynced phone edit" && local.syncState == .queued)
        let concurrent = remote(id, journal: UUID().uuidString.lowercased(), description: "Concurrent computer edit")
        try apply([concurrent], revision: 5)
        precondition(local.syncState == .conflict && local.descriptionText == "Unsynced phone edit")
        let coordinator = SyncCoordinator(credentials: nil, persistCredentials: { _ in })
        try coordinator.resolveConflict(local, keeping: .computer, context: context)
        precondition(local.descriptionText == "Concurrent computer edit" && local.syncState == .posted)
        precondition(local.note == "Keep my note" && local.receiptImageData == Data([1, 2, 3]))

        let categoryID = UUID().uuidString.lowercased()
        local.categoryID = categoryID
        local.categoryPath = "Old group / Dining"
        let accountJSON = """
        {"id":"\(accountID)","name":"Renamed cash","type":"asset","currency_code":"HKD", "card_network":"", "current_balance":"1000.00"}
        """
        let account = try JSONDecoder().decode(ReferenceSnapshot.Account.self, from: Data(accountJSON.utf8))
        var references = ReferenceSnapshot(ledgerID: ledger.id, actor: "test", revision: 5, unchanged: false,
            ledger: .init(id: ledger.id, name: ledger.name, reportingCurrency: "HKD"), timezone: ledger.timezone,
            accounts: [account], categories: [.init(id: categoryID, name: "Dining", type: "expense",
                fullPath: "Living / Dining", parentID: nil, isLeaf: true, iconKey: nil, color: nil,
                notes: nil, sortOrder: 0, archivedAt: "2026-10-10T00:00:00Z")], tags: [], currencies: [])
        references.profile = UserProfileSnapshot(username: "test", displayName: "Display name",
                                                  avatarURL: "/uploads/avatars/test.png?v=1")
        try ReferenceDataService.apply(references, context: context)
        let storedCategory = try context.fetch(FetchDescriptor<CategorySnapshot>()).first!
        precondition(storedCategory.isArchived && local.categoryPath == "Living / Dining")
        precondition(local.sourceAccountName == "Renamed cash" && local.syncState == .posted)
        precondition(ledger.userProfile?.name == "Display name")
        ledger.avatarImageURL = references.profile?.avatarURL
        ledger.avatarImageData = Data([1, 2, 3])
        let offlineCredentials = VestryCredentials(baseURL: URL(string: "https://offline.invalid")!,
            accessToken: "unused", accountEmail: "Computer")
        // Cached avatar needs no network; clearing it and renaming the profile
        // must apply even when there are no bookkeeping changes.
        try await ReferenceDataService.refreshAvatar(context: context, credentials: offlineCredentials)
        let profileOnly = """
        {"ledger_id":"\(ledger.id)","actor":"test","revision":5,"unchanged":true,
         "timezone":"Asia/Hong_Kong","profile":{"username":"test","display_name":"Renamed user","avatar_url":null}}
        """
        try ReferenceDataService.apply(JSONDecoder().decode(ReferenceSnapshot.self, from: Data(profileOnly.utf8)), context: context)
        try await ReferenceDataService.refreshAvatar(context: context, credentials: offlineCredentials)
        precondition(ledger.userProfile?.name == "Renamed user" && ledger.revision == 5)
        precondition(ledger.avatarImageData == nil && ledger.avatarImageURL == nil)
        precondition(local.sourceAccountName == "Renamed cash" && local.syncState == .posted)

        local.descriptionText = "Another local edit"
        local.markChanged()
        try apply([], deleted: [id], revision: 6)
        precondition(local.syncState == .conflict && local.remoteDeleted && !local.isTombstoned)
        try coordinator.resolveConflict(local, keeping: .phone, context: context)
        precondition(local.remoteTransactionID == nil && local.syncState == .queued)

        // A committed POST with a lost acknowledgement must not insert a second
        // local row or change the frozen pending request.
        let pendingID = UUID().uuidString.lowercased()
        let pending = SyncedTransaction(id: pendingID, journalEntryID: UUID().uuidString.lowercased(),
            idempotencyKey: local.idempotencyKey, type: .expense, amountDecimal: "80.10", currency: "HKD",
            description: "Uploaded original", date: "2026-10-10", sourceAccountID: accountID,
            destinationAccountID: nil, categoryID: nil, tags: [], entryKind: "expense", sourceType: "transaction",
            excludeFromBudget: false, excludeFromEI: false)
        local.pendingOperationMethod = "POST"
        local.pendingOperationData = Data("exact original request".utf8)
        try apply([pending], revision: 7)
        let count = try context.fetchCount(FetchDescriptor<CapturedTransaction>())
        precondition(count == 1)
        precondition(local.pendingOperationData == Data("exact original request".utf8))
        precondition(local.descriptionText == "Another local edit")
        precondition(MoneyInput.minorUnits(from: "80.10") == 8010)
        precondition(MoneyInput.minorUnits(from: "12.345") == nil)
        precondition(MoneyInput.minorUnits(from: "12abc") == nil)
        print("PASS: paged replay, checkpoint, desktop edits, offline edits, conflicts, tombstones, receipt retention, pending request preservation, exact input, profile-only updates and offline avatar cache")
    }
}
