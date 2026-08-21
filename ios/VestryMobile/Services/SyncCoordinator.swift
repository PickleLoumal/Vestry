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

    var isBound: Bool { VestryCredentials.current != nil }
    var accountEmail: String { VestryCredentials.current?.accountEmail ?? "尚未绑定 Vestry 账户" }

    func bind(baseURL: URL, accessToken: String, email: String) async throws {
        let candidate = VestryCredentials(
            baseURL: baseURL,
            accessToken: accessToken,
            accountEmail: email
        )
        let _: BindingProbe = try await VestryAPIClient.shared.send(
            "/transactions/accounts/all",
            method: "GET",
            credentials: candidate
        )
        try VestryCredentials.save(baseURL: baseURL, accessToken: accessToken, accountEmail: email)
        activity = .idle
    }

    func unbind() throws {
        try VestryCredentials.clear()
        activity = .blocked
        lastSuccessfulSync = nil
    }

    func synchronize(context: ModelContext) async {
        guard activity != .syncing else { return }
        guard let credentials = VestryCredentials.current else {
            activity = .blocked
            return
        }
        activity = .syncing

        try? await ReferenceDataService.refresh(context: context, credentials: credentials)

        let descriptor = FetchDescriptor<CapturedTransaction>(
            predicate: #Predicate {
                $0.syncStateRaw == "queued" || $0.syncStateRaw == "local" || $0.syncStateRaw == "needsReview"
            },
            sortBy: [SortDescriptor(\.createdAt)]
        )
        guard let pending = try? context.fetch(descriptor), !pending.isEmpty else {
            lastSuccessfulSync = .now
            activity = .idle
            return
        }

        for transaction in pending {
            guard transaction.sourceAccountID != nil else {
                transaction.syncState = .needsReview
                transaction.lastSyncError = "请选择有效账户后再同步"
                continue
            }
            transaction.syncState = .syncing
            do {
                if transaction.isTombstoned {
                    try await delete(transaction, credentials: credentials)
                    context.delete(transaction)
                } else {
                    let remoteID = try await write(transaction, credentials: credentials)
                    transaction.remoteTransactionID = remoteID ?? transaction.remoteTransactionID
                    transaction.syncState = .posted
                    transaction.lastSyncError = nil
                }
                try context.save()
            } catch {
                transaction.syncState = .queued
                transaction.lastSyncError = error.localizedDescription
                try? context.save()
                activity = .failed(error.localizedDescription)
                return
            }
        }

        lastSuccessfulSync = .now
        activity = .idle
    }

    private func write(
        _ transaction: CapturedTransaction,
        credentials: VestryCredentials
    ) async throws -> String? {
        let request = TransactionWriteRequest(transaction)
        let path: String
        let method: String
        if let remoteID = transaction.remoteTransactionID {
            path = "/transactions/\(remoteID)"
            method = "PUT"
            let response: TransactionWriteResponse = try await VestryAPIClient.shared.send(
                path,
                method: method,
                body: TransactionUpdateRequest(transaction),
                credentials: credentials
            )
            guard response.success else {
                throw SyncFailure.rejected(response.message)
            }
            return response.transaction?.id
        } else {
            path = "/transactions"
            method = "POST"
        }
        let response: TransactionWriteResponse = try await VestryAPIClient.shared.send(
            path,
            method: method,
            body: request,
            credentials: credentials
        )
        guard response.success else {
            throw SyncFailure.rejected(response.message)
        }
        return response.transaction?.id
    }

    private func delete(
        _ transaction: CapturedTransaction,
        credentials: VestryCredentials
    ) async throws {
        guard let remoteID = transaction.remoteTransactionID else { return }
        let response: DeleteResponse = try await VestryAPIClient.shared.send(
            "/transactions/\(remoteID)",
            method: "DELETE",
            credentials: credentials
        )
        guard response.success else { throw SyncFailure.rejected(response.message) }
    }

    enum SyncFailure: LocalizedError {
        case rejected(String)

        var errorDescription: String? {
            switch self {
            case let .rejected(message): message
            }
        }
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

        init(_ transaction: CapturedTransaction) {
            type = transaction.kindRaw
            amount = MoneyInput.text(from: transaction.amountMinorUnits)
            currency = transaction.currencyCode
            description = transaction.descriptionText
            date = transaction.transactionDate.formatted(.iso8601.year().month().day())
            sourceAccountID = transaction.sourceAccountID ?? ""
            destinationAccountID = transaction.destinationAccountID
            categoryID = transaction.categoryID
            tags = transaction.businessTag.map { [$0] } ?? []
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

        init(_ transaction: CapturedTransaction) {
            type = transaction.kindRaw
            amount = MoneyInput.text(from: transaction.amountMinorUnits)
            currency = transaction.currencyCode
            description = transaction.descriptionText
            date = transaction.transactionDate.formatted(.iso8601.year().month().day())
            sourceAccountID = transaction.sourceAccountID ?? ""
            destinationAccountID = transaction.destinationAccountID
            categoryID = transaction.categoryID
            tags = transaction.businessTag.map { [$0] } ?? []
        }

        enum CodingKeys: String, CodingKey {
            case type, amount, currency, description, date, tags
            case sourceAccountID = "source_account_id"
            case destinationAccountID = "destination_account_id"
            case categoryID = "category_id"
        }

        func encode(to encoder: Encoder) throws {
            var container = encoder.container(keyedBy: CodingKeys.self)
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

    private struct RemoteTransaction: Decodable, Sendable { let id: String }
    private struct DeleteResponse: Decodable, Sendable { let success: Bool; let message: String }
    private struct BindingProbe: Decodable, Sendable {
        let accounts: [BindingAccount]
    }
    private struct BindingAccount: Decodable, Sendable { let id: String }
}
