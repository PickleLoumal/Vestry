import Foundation
import SwiftData

@MainActor
enum ReferenceDataService {
    static func refresh(context: ModelContext, credentials: VestryCredentials) async throws {
        async let accountsRequest: AccountsResponse = VestryAPIClient.shared.send(
            "/transactions/accounts/all",
            method: "GET",
            credentials: credentials
        )
        async let categoriesRequest: CategoriesResponse = VestryAPIClient.shared.send(
            "/categories",
            method: "GET",
            credentials: credentials
        )
        let (remoteAccounts, remoteCategories) = try await (accountsRequest, categoriesRequest)

        let localAccounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let localCategories = try context.fetch(FetchDescriptor<CategorySnapshot>())
        let accountsByID = Dictionary(uniqueKeysWithValues: localAccounts.map { ($0.id, $0) })
        let categoriesByID = Dictionary(uniqueKeysWithValues: localCategories.map { ($0.id, $0) })

        for (index, remote) in remoteAccounts.accounts.enumerated() {
            if let local = accountsByID[remote.id] {
                local.name = remote.name
                local.currencyCode = remote.currencyCode
                local.cardLast4 = remote.cardLast4
                local.isArchived = false
                local.sortOrder = index
            } else {
                context.insert(AccountSnapshot(
                    id: remote.id,
                    name: remote.name,
                    currencyCode: remote.currencyCode,
                    symbolName: accountSymbol(remote.accountType),
                    cardLast4: remote.cardLast4,
                    sortOrder: index
                ))
            }
        }

        for remote in remoteCategories.items {
            guard let kind = TransactionKind(rawValue: remote.type), kind != .transfer else { continue }
            if let local = categoriesByID[remote.id] {
                local.name = remote.name
                local.fullPath = remote.fullPath
                local.kindRaw = kind.rawValue
                local.symbolName = categorySymbol(remote.fullPath)
                local.isLeaf = remote.isLeaf
                local.sortOrder = remote.sortOrder
            } else {
                context.insert(CategorySnapshot(
                    id: remote.id,
                    name: remote.name,
                    fullPath: remote.fullPath,
                    kind: kind,
                    symbolName: categorySymbol(remote.fullPath),
                    isLeaf: remote.isLeaf,
                    sortOrder: remote.sortOrder
                ))
            }
        }

        if !remoteAccounts.accounts.isEmpty {
            localAccounts.filter { $0.id.hasPrefix("preview-") }.forEach { context.delete($0) }
        }
        if !remoteCategories.items.isEmpty {
            localCategories.filter { $0.id.hasPrefix("preview-") }.forEach { context.delete($0) }
        }
        try context.save()
    }

    private static func accountSymbol(_ type: String) -> String {
        switch type.lowercased() {
        case let value where value.contains("credit"): "creditcard.fill"
        case let value where value.contains("cash"): "banknote.fill"
        case let value where value.contains("bank"): "building.columns.fill"
        default: "wallet.bifold.fill"
        }
    }

    private static func categorySymbol(_ path: String) -> String {
        if path.contains("餐饮") { return "fork.knife" }
        if path.contains("交通") { return "car.fill" }
        if path.contains("收入") { return "arrow.down.left" }
        return "tag.fill"
    }

    private struct AccountsResponse: Decodable, Sendable {
        let accounts: [RemoteAccount]
    }

    private struct RemoteAccount: Decodable, Sendable {
        let id: String
        let name: String
        let accountType: String
        let currencyCode: String
        let cardLast4: String?

        enum CodingKeys: String, CodingKey {
            case id, name
            case accountType = "type"
            case currencyCode = "currency_code"
            case cardLast4 = "card_last4"
        }
    }

    private struct CategoriesResponse: Decodable, Sendable {
        let items: [RemoteCategory]
    }

    private struct RemoteCategory: Decodable, Sendable {
        let id: String
        let name: String
        let type: String
        let fullPath: String
        let isLeaf: Bool
        let iconKey: String?
        let sortOrder: Int

        enum CodingKeys: String, CodingKey {
            case id, name, type
            case fullPath = "full_path"
            case isLeaf = "is_leaf"
            case iconKey = "icon_key"
            case sortOrder = "sort_order"
        }
    }
}
