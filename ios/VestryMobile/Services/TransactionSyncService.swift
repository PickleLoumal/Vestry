import Foundation
import SwiftData

struct TransactionSnapshotPage: Decodable, Sendable {
    let ledgerID: String
    let actor: String
    let revision: Int64
    let unchanged: Bool
    let transactions: [SyncedTransaction]
    let deletedIDs: [String]
    let nextAfterID: String?
    enum CodingKeys: String, CodingKey {
        case ledgerID = "ledger_id", nextAfterID = "next_after_id"
        case deletedIDs = "deleted_ids"
        case actor, revision, unchanged, transactions
    }
}

struct SyncedTransaction: Codable, Sendable {
    let id: String
    let journalEntryID: String
    let idempotencyKey: String?
    let type: TransactionKind
    let amountDecimal: String
    let currency: String
    let description: String
    let date: String
    let sourceAccountID: String
    let destinationAccountID: String?
    let categoryID: String?
    let tags: [String]
    let entryKind: String
    let sourceType: String
    let excludeFromBudget: Bool
    let excludeFromEI: Bool

    enum CodingKeys: String, CodingKey {
        case id, type, currency, description, date, tags
        case journalEntryID = "journal_entry_id", idempotencyKey = "idempotency_key"
        case amountDecimal = "amount_decimal", sourceAccountID = "source_account_id"
        case destinationAccountID = "destination_account_id", categoryID = "category_id"
        case entryKind = "entry_kind", sourceType = "source_type"
        case excludeFromBudget = "exclude_from_budget", excludeFromEI = "exclude_from_ei"
    }
}

@MainActor
enum TransactionSyncService {
    static func refresh(context: ModelContext, credentials: VestryCredentials,
                        client: VestryAPIClient = .shared) async throws {
        guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first,
              credentials.ledgerID == ledger.id else {
            throw SyncCoordinator.SyncFailure.rejected("流水同步缺少匹配的账本绑定")
        }
        var revision: Int64?
        var afterID: String?
        var seenCursors = Set<String>()
        repeat {
            try Task.checkCancellation()
            var path = "/sync/transactions?ledger_id=\(ledger.id)"
            if let known = ledger.transactionRevision {
                path += "&known_revision=\(known)"
            }
            if let revision, let afterID {
                path += "&snapshot_revision=\(revision)&after_id=\(afterID)"
            }
            let page: TransactionSnapshotPage = try await client.send(path, method: "GET", credentials: credentials)
            guard page.ledgerID == ledger.id, credentials.actor == page.actor,
                  revision == nil || revision == page.revision else {
                throw SyncCoordinator.SyncFailure.rejected("流水快照的账户或版本不一致")
            }
            if page.unchanged {
                guard revision == nil, page.revision == ledger.transactionRevision,
                      page.transactions.isEmpty, page.deletedIDs.isEmpty, page.nextAfterID == nil else {
                    throw SyncCoordinator.SyncFailure.rejected("流水快照不完整")
                }
                return
            }
            revision = page.revision
            afterID = page.nextAfterID
            if let afterID {
                guard UUID(uuidString: afterID) != nil,
                      seenCursors.insert(afterID).inserted else {
                    throw SyncCoordinator.SyncFailure.rejected("流水分页未向前推进")
                }
            }
            // Commit one bounded batch at a time; only the final page advances
            // the checkpoint. A retry upserts the same stable IDs.
            try apply(page.transactions, deletedIDs: page.deletedIDs, revision: page.revision,
                complete: afterID == nil, ledger: ledger, context: context)
        } while afterID != nil
    }

    static func apply(_ records: [SyncedTransaction], deletedIDs: [String], revision: Int64, complete: Bool,
                      ledger: LedgerSnapshot, context: ModelContext) throws {
        guard Set(records.map(\.id)).count == records.count else {
            throw SyncCoordinator.SyncFailure.rejected("流水快照包含重复身份")
        }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: ledger.timezone)
        formatter.dateFormat = "yyyy-MM-dd"
        formatter.isLenient = false
        // Validate every record before touching SwiftData. Keep exact remote
        // values for currency precisions the existing form cannot represent.
        let prepared = try records.map { remote -> (SyncedTransaction, Decimal, Date, Data) in
            guard UUID(uuidString: remote.id) != nil, UUID(uuidString: remote.journalEntryID) != nil,
                  let amount = Decimal(string: remote.amountDecimal, locale: Locale(identifier: "en_US_POSIX")),
                  amount > 0, amount * 100 <= Decimal(Int64.max),
                  let date = formatter.date(from: remote.date), formatter.string(from: date) == remote.date else {
                throw SyncCoordinator.SyncFailure.rejected("流水快照包含无效金额或日期")
            }
            return (remote, amount, date, try JSONEncoder().encode(remote))
        }
        let ledgerID = ledger.id
        // Compare the optional column directly: coalescing it inside IN is
        // not supported by SwiftData's SQL translator.
        let identities = (records.map(\.id) + deletedIDs).map(Optional.some)
        let keys = records.compactMap(\.idempotencyKey)
        let locals = try context.fetch(FetchDescriptor<CapturedTransaction>(predicate: #Predicate {
            $0.remoteLedgerID == ledgerID &&
            (identities.contains($0.remoteTransactionID) || keys.contains($0.idempotencyKey))
        }))
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let categories = try context.fetch(FetchDescriptor<CategorySnapshot>())
        let byRemote = Dictionary(grouping: locals.filter { $0.remoteLedgerID == ledger.id && $0.remoteTransactionID != nil },
                                  by: { $0.remoteTransactionID! })
        let byKey = Dictionary(grouping: locals.filter { $0.remoteLedgerID == ledger.id }, by: \.idempotencyKey)
        let deleted = Set(deletedIDs)
        do {
            for (remote, amount, date, data) in prepared {
                let candidates = byRemote[remote.id] ?? remote.idempotencyKey.flatMap { byKey[$0] } ?? []
                guard candidates.count <= 1 else {
                    throw SyncCoordinator.SyncFailure.rejected("本机存在重复流水身份，请先核对")
                }
                let local: CapturedTransaction
                if let existing = candidates.first {
                    local = existing
                    local.remotePayloadData = data
                    local.remoteDeleted = false
                    // An unacknowledged write is resolved by replaying its
                    // original request, never inferred from a subsequent read.
                    if local.pendingOperationMethod != nil { continue }
                    if local.syncState != .posted {
                        if let confirmed = local.remoteJournalEntryID, confirmed != remote.journalEntryID {
                            local.syncState = .conflict
                            local.lastSyncError = "电脑与手机都修改了此流水；本机修改已保留"
                        }
                        continue
                    }
                } else {
                    local = CapturedTransaction(kind: remote.type, amountMinorUnits: 1, currencyCode: remote.currency,
                        descriptionText: remote.description, transactionDate: date, sourceAccountID: remote.sourceAccountID,
                        sourceAccountName: "", syncState: .posted)
                    context.insert(local)
                }
                local.remoteTransactionID = remote.id
                local.remoteJournalEntryID = remote.journalEntryID
                local.remoteLedgerID = ledger.id
                local.remotePayloadData = data
                local.remoteAmountDecimal = remote.amountDecimal
                local.amountMinorUnits = NSDecimalNumber(decimal: amount * 100).int64Value
                // Lifecycle-owned entries must stay under their desktop domain
                // commands. The phone may still display their canonical facts.
                local.remoteReadOnly = Decimal(local.amountMinorUnits) != amount * 100
                    || !["expense", "income", "transfer"].contains(remote.entryKind)
                local.kind = remote.type
                local.currencyCode = remote.currency
                local.descriptionText = remote.description
                local.transactionDate = date
                local.sourceAccountID = remote.sourceAccountID
                local.sourceAccountName = accounts.first { $0.id == remote.sourceAccountID }?.displayName ?? ""
                local.destinationAccountID = remote.destinationAccountID
                local.destinationAccountName = accounts.first { $0.id == remote.destinationAccountID }?.displayName
                local.categoryID = remote.categoryID
                local.categoryPath = categories.first { $0.id == remote.categoryID }?.fullPath
                local.businessTag = remote.tags.first { BusinessTag(rawValue: $0) != nil }
                local.additionalTags = remote.tags.filter { $0 != local.businessTag }
                local.isTombstoned = false
                local.lastSyncError = nil
            }
            for local in locals where local.remoteLedgerID == ledger.id {
                guard let remoteID = local.remoteTransactionID, deleted.contains(remoteID) else { continue }
                local.remotePayloadData = nil
                local.remoteDeleted = true
                if local.pendingOperationMethod != nil { continue }
                if local.syncState == .posted || local.isTombstoned {
                    // Retain the local receipt and note even after remote void.
                    local.isTombstoned = true
                    local.syncState = .posted
                } else {
                    local.syncState = .conflict
                    local.lastSyncError = "电脑已删除此流水；本机修改已保留"
                }
            }
            if complete { ledger.transactionRevision = revision }
            try context.save()
        } catch {
            context.rollback()
            throw error
        }
    }
}
