import Foundation
import Observation
import SwiftData

@MainActor
@Observable
final class SyncCoordinator {
    enum Activity: Equatable {
        case idle
        case syncing
        case blocked
        case failed(String)
    }

    var activity: Activity = .idle
    var lastSuccessfulSync: Date?
    private(set) var credentials: VestryCredentials?
    @ObservationIgnored private let persistCredentials: (VestryCredentials) throws -> Void
    var isBound: Bool { credentials != nil }
    var accountEmail: String { credentials?.accountEmail ?? "尚未绑定电脑" }

    init(credentials: VestryCredentials? = .current,
         persistCredentials: @escaping (VestryCredentials) throws -> Void = { try $0.persist() }) {
        self.credentials = credentials
        self.persistCredentials = persistCredentials
    }

    func bind(pairingText: String, context: ModelContext) async throws {
        guard activity != .syncing else { throw SyncFailure.rejected("请等待当前同步完成") }
        if try context.fetch(FetchDescriptor<LedgerSnapshot>()).first?.isIndependent == true {
            try IndependentLedger.requireUnused(context: context)
        }
        let pairing = try ComputerPairing.decode(pairingText)
        var candidate = try await ComputerDiscovery.resolve(pairing.credentials())
        let snapshot = try await ReferenceDataService.fetch(credentials: candidate)
        guard !snapshot.unchanged else { throw SyncFailure.rejected("绑定电脑需要完整的账本快照") }
        candidate.ledgerID = snapshot.ledgerID
        try ReferenceDataService.apply(snapshot, context: context)
        try persistCredentials(candidate)
        credentials = candidate
        activity = .idle
    }

    func unbind() throws {
        guard activity != .syncing else { throw SyncFailure.rejected("请等待当前同步完成") }
        try VestryCredentials.clear()
        credentials = nil
        activity = .blocked
        lastSuccessfulSync = nil
    }

    enum ConflictResolution { case computer, phone }

    /// Invoked only after the caller chooses which version to retain. A deleted
    /// remote event is recreated with a new identity when keeping the phone copy.
    func resolveConflict(_ transaction: CapturedTransaction, keeping resolution: ConflictResolution,
                         context: ModelContext) throws {
        guard activity != .syncing, transaction.syncState == .conflict,
              let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first,
              transaction.remoteLedgerID == ledger.id else {
            throw SyncFailure.rejected("请等待同步完成并选择当前账本的冲突流水")
        }
        let remote = try transaction.remotePayloadData.map { try JSONDecoder().decode(SyncedTransaction.self, from: $0) }
        guard remote != nil || transaction.remoteDeleted else {
            throw SyncFailure.rejected("请先同步取得电脑上的冲突版本")
        }
        transaction.pendingOperationData = nil
        transaction.pendingOperationMethod = nil
        transaction.pendingOperationPath = nil
        transaction.pendingOperationRevision = nil
        transaction.lastSyncError = nil
        switch resolution {
        case .computer:
            transaction.syncState = .posted
            if let remote {
                try TransactionSyncService.apply([remote], deletedIDs: [], revision: ledger.transactionRevision ?? 0,
                    complete: false, ledger: ledger, context: context)
            } else {
                transaction.isTombstoned = true
            }
        case .phone:
            if let remote {
                transaction.remoteJournalEntryID = remote.journalEntryID
            } else {
                transaction.remoteTransactionID = nil
                transaction.remoteJournalEntryID = nil
                transaction.remoteDeleted = false
                transaction.idempotencyKey = "mobile:\(UUID().uuidString.lowercased())"
            }
            transaction.remoteAmountDecimal = nil
            transaction.markChanged()
        }
        try context.save()
    }

    func runForegroundSync(context: ModelContext) async {
        var delay = 3
        while isBound && !Task.isCancelled {
            await synchronize(context: context)
            if case .failed = activity { delay = min(delay * 2, 60) } else { delay = 3 }
            do { try await Task.sleep(for: .seconds(delay)) } catch { return }
        }
    }

    func synchronize(context: ModelContext) async {
        guard activity != .syncing else { return }
        guard let credentials else { activity = .blocked; return }
        activity = .syncing
        do {
            if try context.fetch(FetchDescriptor<LedgerSnapshot>()).first?.isIndependent == true {
                activity = .blocked
                return
            }
            let credentials = try await ComputerDiscovery.resolve(credentials)
            self.credentials = credentials
            try await ReferenceDataService.refresh(context: context, credentials: credentials)
            guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first else {
                throw SyncFailure.rejected("尚未取得电脑账本信息")
            }
            let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
            let categories = try context.fetch(FetchDescriptor<CategorySnapshot>())
            let descriptor = FetchDescriptor<CapturedTransaction>(
                predicate: #Predicate {
                    $0.syncStateRaw == "queued" || $0.syncStateRaw == "local" ||
                    $0.syncStateRaw == "syncing"
                }, sortBy: [SortDescriptor(\.createdAt)]
            )
            let pending = try context.fetch(descriptor)
            var wrote = false
            for transaction in pending {
                try Task.checkCancellation()
                if let remoteLedgerID = transaction.remoteLedgerID, remoteLedgerID != ledger.id {
                    transaction.syncState = .conflict
                    transaction.lastSyncError = "此流水属于其他电脑账本，未自动迁移"
                    try context.save()
                    continue
                }
                // A local deletion never needs an account or a network write.
                if transaction.isTombstoned && transaction.remoteTransactionID == nil && transaction.pendingOperationData == nil {
                    context.delete(transaction)
                    try context.save()
                    continue
                }
                // Retry exactly what was durably queued, even if the user edited
                // the row while a previous request's response was lost.
                if transaction.pendingOperationMethod == nil {
                    if let message = validationError(transaction, accounts: accounts, categories: categories) {
                        transaction.syncState = .needsReview
                        transaction.lastSyncError = message
                        try context.save()
                        continue
                    }
                    if transaction.remoteTransactionID != nil && transaction.remoteJournalEntryID == nil {
                        transaction.syncState = .conflict
                        transaction.lastSyncError = "旧流水缺少电脑版本，需核对后再修改；未覆盖电脑数据"
                        try context.save()
                        continue
                    }
                    try enqueue(transaction, ledger: ledger)
                }
                transaction.syncState = .syncing
                try context.save()
                do {
                    let method = transaction.pendingOperationMethod!
                    let path = transaction.pendingOperationPath!
                    let sentRevision = transaction.pendingOperationRevision!
                    if method == "DELETE" {
                        let response: DeleteResponse = try await VestryAPIClient.shared.send(path, method: method,
                            encodedBody: nil, credentials: credentials)
                        if !response.success {
                            // DELETE can commit before the connection disappears.
                            // Missing afterward means the deletion already completed.
                            do {
                                let _: RemoteTransaction = try await VestryAPIClient.shared.send(
                                    "/transactions/\(transaction.remoteTransactionID!)", method: "GET", credentials: credentials)
                                throw SyncFailure.rejected(response.message)
                            } catch VestryAPIClient.APIError.server(status: 404, detail: _) { }
                        }
                        context.delete(transaction)
                    } else {
                        let response: TransactionWriteResponse = try await VestryAPIClient.shared.send(path, method: method,
                            encodedBody: transaction.pendingOperationData, credentials: credentials)
                        guard response.success, let remote = response.transaction,
                              UUID(uuidString: remote.id) != nil, UUID(uuidString: remote.journalEntryID) != nil else {
                            throw SyncFailure.rejected("电脑未返回有效入账凭证；保留原请求等待重试")
                        }
                        transaction.remoteTransactionID = remote.id
                        transaction.remoteJournalEntryID = remote.journalEntryID
                        transaction.remoteLedgerID = ledger.id
                        transaction.pendingOperationData = nil
                        transaction.pendingOperationMethod = nil
                        transaction.pendingOperationPath = nil
                        transaction.pendingOperationRevision = nil
                        transaction.syncState = transaction.revision == sentRevision && !transaction.isTombstoned ? .posted : .queued
                        transaction.lastSyncError = nil
                    }
                    wrote = true
                    try context.save()
                } catch VestryAPIClient.APIError.server(status: 409, detail: let detail) {
                    transaction.syncState = .conflict
                    transaction.lastSyncError = detail ?? "电脑流水已变化，请核对后再同步"
                    try context.save()
                } catch VestryAPIClient.APIError.server(status: let status, detail: let detail) where status == 400 || status == 422 {
                    transaction.syncState = .needsReview
                    transaction.lastSyncError = detail ?? "流水内容需要处理"
                    transaction.pendingOperationData = nil
                    transaction.pendingOperationMethod = nil
                    transaction.pendingOperationPath = nil
                    transaction.pendingOperationRevision = nil
                    try context.save()
                } catch {
                    transaction.syncState = .queued
                    transaction.lastSyncError = error.localizedDescription
                    try context.save()
                    throw error
                }
            }
            // Refresh balances and the committed transaction projection after
            // writes. This also picks up desktop changes made during upload.
            if wrote {
                try await ReferenceDataService.refresh(context: context, credentials: credentials)
            }
            try await TransactionSyncService.refresh(context: context, credentials: credentials)
            try await ReferenceDataService.refreshAvatar(context: context, credentials: credentials)
            lastSuccessfulSync = .now
            activity = .idle
        } catch {
            activity = .failed(error.localizedDescription)
        }
    }

    private func validationError(_ transaction: CapturedTransaction, accounts: [AccountSnapshot], categories: [CategorySnapshot]) -> String? {
        if transaction.remoteReadOnly { return "此流水包含手机暂不支持的精度或业务类型，请在电脑处理" }
        if transaction.isTombstoned { return nil }
        guard let account = accounts.first(where: { $0.id == transaction.sourceAccountID && !$0.isArchived }),
              !account.id.hasPrefix("preview-") else { return "请选择电脑上的有效账户后再同步" }
        guard account.currencyCode == transaction.currencyCode else { return "流水币种与账户不同，请先核对结算金额" }
        if transaction.kind == .transfer {
            guard let destination = accounts.first(where: { $0.id == transaction.destinationAccountID && !$0.isArchived }),
                  destination.id != account.id, destination.currencyCode == account.currencyCode else {
                return "请选择有效的同币种转入账户"
            }
        } else if let categoryID = transaction.categoryID {
            guard categories.contains(where: { $0.id == categoryID && !$0.isArchived && $0.kind == transaction.kind }) else {
                return "分类已删除或改变，请重新选择分类"
            }
        }
        return nil
    }

    private func enqueue(_ transaction: CapturedTransaction, ledger: LedgerSnapshot) throws {
        let encoder = JSONEncoder()
        let method: String
        let path: String
        let body: Data?
        if let remoteID = transaction.remoteTransactionID {
            if transaction.isTombstoned {
                method = "DELETE"
                path = "/transactions/\(remoteID)?expected_journal_entry_id=\(transaction.remoteJournalEntryID!)"
                body = nil
            } else {
                method = "PUT"
                path = "/transactions/\(remoteID)"
                body = try encoder.encode(TransactionUpdateRequest(transaction, timezone: ledger.timezone))
            }
        } else {
            method = "POST"
            path = "/transactions"
            body = try encoder.encode(TransactionWriteRequest(transaction, timezone: ledger.timezone))
        }
        transaction.pendingOperationRevision = transaction.revision
        transaction.remoteLedgerID = ledger.id
        transaction.pendingOperationData = body
        transaction.pendingOperationMethod = method
        transaction.pendingOperationPath = path
    }

    nonisolated private static func businessDate(_ date: Date, timezone: String) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: timezone)
        formatter.dateFormat = "yyyy-MM-dd"
        return formatter.string(from: date)
    }

    enum SyncFailure: LocalizedError {
        case rejected(String)
        var errorDescription: String? { if case let .rejected(message) = self { message } else { nil } }
    }

    private struct TransactionWriteRequest: Encodable, Sendable {
        let type: String
        let amount: String
        let currency: String
        let description: String
        let date: String
        let sourceAccountID: String
        let destinationAccountID: String?
        let categoryID: String?
        let tags: [String]
        let notes: String?
        let idempotencyKey: String?

        init(_ transaction: CapturedTransaction, timezone: String) {
            type = transaction.kindRaw
            amount = MoneyInput.text(from: transaction.amountMinorUnits)
            currency = transaction.currencyCode
            description = transaction.descriptionText
            date = SyncCoordinator.businessDate(transaction.transactionDate, timezone: timezone)
            sourceAccountID = transaction.sourceAccountID ?? ""
            destinationAccountID = transaction.destinationAccountID
            categoryID = transaction.categoryID
            tags = (transaction.businessTag.map { [$0] } ?? []) + transaction.additionalTags
            notes = transaction.note.isEmpty ? nil : transaction.note
            idempotencyKey = transaction.remoteTransactionID == nil ? transaction.idempotencyKey : nil
        }

        enum CodingKeys: String, CodingKey {
            case type, amount, currency, description, date, tags, notes
            case sourceAccountID = "source_account_id"
            case destinationAccountID = "destination_account_id"
            case categoryID = "category_id"
            case idempotencyKey = "idempotency_key"
        }
    }

    private struct TransactionUpdateRequest: Encodable, Sendable {
        let type: String
        let amount: String
        let currency: String
        let description: String
        let date: String
        let sourceAccountID: String
        let destinationAccountID: String?
        let categoryID: String?
        let tags: [String]
        let expectedJournalEntryID: String?

        init(_ transaction: CapturedTransaction, timezone: String) {
            expectedJournalEntryID = transaction.remoteJournalEntryID
            type = transaction.kindRaw
            amount = MoneyInput.text(from: transaction.amountMinorUnits)
            currency = transaction.currencyCode
            description = transaction.descriptionText
            date = SyncCoordinator.businessDate(transaction.transactionDate, timezone: timezone)
            sourceAccountID = transaction.sourceAccountID ?? ""
            destinationAccountID = transaction.destinationAccountID
            categoryID = transaction.categoryID
            tags = (transaction.businessTag.map { [$0] } ?? []) + transaction.additionalTags
        }

        enum CodingKeys: String, CodingKey {
            case type, amount, currency, description, date, tags
            case expectedJournalEntryID = "expected_journal_entry_id"
            case sourceAccountID = "source_account_id"
            case destinationAccountID = "destination_account_id"
            case categoryID = "category_id"
        }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
            try container.encode(expectedJournalEntryID, forKey: .expectedJournalEntryID)
            try container.encode(type, forKey: .type)
            try container.encode(amount, forKey: .amount)
            try container.encode(currency, forKey: .currency)
            try container.encode(description, forKey: .description)
            try container.encode(date, forKey: .date)
            try container.encode(sourceAccountID, forKey: .sourceAccountID)
            try container.encode(tags, forKey: .tags)
            if let destinationAccountID {
                try container.encode(destinationAccountID, forKey: .destinationAccountID)
            } else {
                try container.encodeNil(forKey: .destinationAccountID)
            }
            if let categoryID {
                try container.encode(categoryID, forKey: .categoryID)
            } else {
                try container.encodeNil(forKey: .categoryID)
            }
        }
    }

    private struct TransactionWriteResponse: Decodable, Sendable {
        let success: Bool
        let transaction: RemoteTransaction?
        let message: String
    }

    private struct RemoteTransaction: Decodable, Sendable {
        let id: String
        let journalEntryID: String
        enum CodingKeys: String, CodingKey { case id; case journalEntryID = "journal_entry_id" }
    }
    private struct DeleteResponse: Decodable, Sendable { let success: Bool; let message: String }
}
