import Foundation
import SwiftData

struct ReferenceSnapshot: Decodable, Sendable {
    let ledgerID: String
    let actor: String
    let revision: Int64
    let unchanged: Bool
    let ledger: Ledger?
    let timezone: String?
    let accounts: [Account]?
    let categories: [Category]?
    let tags: [Tag]?
    let currencies: [Currency]?
    var profile: UserProfileSnapshot? = nil

    enum CodingKeys: String, CodingKey {
        case ledgerID = "ledger_id"
        case actor, revision, unchanged, ledger, timezone, accounts, categories, tags, currencies, profile
    }
    struct Ledger: Decodable, Sendable {
        let id: String
        let name: String
        let reportingCurrency: String
        enum CodingKeys: String, CodingKey {
            case id, name
            case reportingCurrency = "reporting_currency"
        }
    }
    struct Account: Codable, Sendable {
        let id: String
        let name: String
        let type: String
        let currencyCode: String
        let cardLast4: String?
        let cardNetwork: String
        let archivedAt: String?
        let currentBalance: Decimal
        let notes: String?
        let creditCard: JSONValue?
        enum CodingKeys: String, CodingKey {
            case id, name, type, notes
            case currencyCode = "currency_code", cardLast4 = "card_last4", cardNetwork = "card_network"
            case archivedAt = "archived_at", currentBalance = "current_balance", creditCard = "credit_card"
        }
        init(from decoder: Decoder) throws {
            let values = try decoder.container(keyedBy: CodingKeys.self)
            id = try values.decode(String.self, forKey: .id)
            name = try values.decode(String.self, forKey: .name)
            type = try values.decode(String.self, forKey: .type)
            currencyCode = try values.decode(String.self, forKey: .currencyCode)
            cardLast4 = try values.decodeIfPresent(String.self, forKey: .cardLast4)
            cardNetwork = try values.decode(String.self, forKey: .cardNetwork)
            archivedAt = try values.decodeIfPresent(String.self, forKey: .archivedAt)
            notes = try values.decodeIfPresent(String.self, forKey: .notes)
            creditCard = try values.decodeIfPresent(JSONValue.self, forKey: .creditCard)
            if let amount = try? values.decode(Decimal.self, forKey: .currentBalance) {
                currentBalance = amount
            } else {
                let raw = try values.decode(String.self, forKey: .currentBalance)
                guard let amount = Decimal(string: raw, locale: Locale(identifier: "en_US_POSIX")) else {
                    throw DecodingError.dataCorruptedError(forKey: .currentBalance, in: values,
                        debugDescription: "Invalid exact account balance")
                }
                currentBalance = amount
            }
        }
    }
    struct Category: Codable, Sendable {
        let id: String
        let name: String
        let type: String
        let fullPath: String
        let parentID: String?
        let isLeaf: Bool
        let iconKey: String?
        let color: String?
        let notes: String?
        let sortOrder: Int
        let archivedAt: String?
        enum CodingKeys: String, CodingKey {
            case id, name, type, color, notes
            case fullPath = "full_path", parentID = "parent_id", isLeaf = "is_leaf"
            case iconKey = "icon_key", sortOrder = "sort_order"
            case archivedAt = "archived_at"
        }
    }
    struct Tag: Decodable, Sendable {
        let id: String
        let name: String
        let isBusiness: Bool
        enum CodingKeys: String, CodingKey { case id, name; case isBusiness = "is_business" }
    }
    struct Currency: Codable, Sendable {
        let code: String
        let minorUnits: Int
        enum CodingKeys: String, CodingKey { case code; case minorUnits = "minor_units" }
    }
}

indirect enum JSONValue: Codable, Sendable {
    case object([String: JSONValue]), array([JSONValue]), string(String), number(Decimal), bool(Bool), null
    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null }
        else if let value = try? container.decode(Bool.self) { self = .bool(value) }
        else if let value = try? container.decode(Decimal.self) { self = .number(value) }
        else if let value = try? container.decode(String.self) { self = .string(value) }
        else if let value = try? container.decode([JSONValue].self) { self = .array(value) }
        else { self = .object(try container.decode([String: JSONValue].self)) }
    }
    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .null: try container.encodeNil()
        case let .bool(value): try container.encode(value)
        case let .number(value): try container.encode(value)
        case let .string(value): try container.encode(value)
        case let .array(value): try container.encode(value)
        case let .object(value): try container.encode(value)
        }
    }
}

@MainActor
enum ReferenceDataService {
    static func fetch(credentials: VestryCredentials, local: LedgerSnapshot? = nil) async throws -> ReferenceSnapshot {
        var path = "/sync/reference"
        if let local {
            path += "?ledger_id=\(local.id)&known_revision=\(local.revision)"
        }
        let snapshot: ReferenceSnapshot = try await VestryAPIClient.shared.send(path, method: "GET", credentials: credentials)
        if let actor = credentials.actor, actor != snapshot.actor {
            throw SyncCoordinator.SyncFailure.rejected("电脑账户与配对授权不一致")
        }
        if let ledgerID = credentials.ledgerID, ledgerID != snapshot.ledgerID {
            throw SyncCoordinator.SyncFailure.rejected("电脑账本已改变，请重新确认绑定；未覆盖本机数据")
        }
        return snapshot
    }

    static func refresh(context: ModelContext, credentials: VestryCredentials) async throws {
        let local = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first
        let snapshot = try await fetch(credentials: credentials, local: local)
        try apply(snapshot, context: context)
    }

    static func apply(_ snapshot: ReferenceSnapshot, context: ModelContext) throws {
        if snapshot.unchanged {
            if let local = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first,
               local.id == snapshot.ledgerID, let timezone = snapshot.timezone {
                local.timezone = timezone
                if let profile = snapshot.profile {
                    local.userProfileJSON = try JSONEncoder().encode(profile)
                }
                try context.save()
            }
            return
        }
        guard let ledger = snapshot.ledger, ledger.id == snapshot.ledgerID,
              let timezone = snapshot.timezone, TimeZone(identifier: timezone) != nil,
              let accounts = snapshot.accounts, let categories = snapshot.categories,
              let tags = snapshot.tags, let currencies = snapshot.currencies,
              Set(accounts.map(\.id)).count == accounts.count,
              Set(categories.map(\.id)).count == categories.count,
              Set(tags.map(\.id)).count == tags.count else {
            throw SyncCoordinator.SyncFailure.rejected("电脑同步快照不完整；本机数据未改变")
        }
        let categoryIDs = Set(categories.map(\.id))
        guard categories.allSatisfy({ $0.parentID == nil || categoryIDs.contains($0.parentID!) }) else {
            throw SyncCoordinator.SyncFailure.rejected("分类层级不完整；本机数据未改变")
        }
        let localLedgers = try context.fetch(FetchDescriptor<LedgerSnapshot>())
        guard localLedgers.allSatisfy({ $0.isIndependent || $0.id == ledger.id }) else {
            throw SyncCoordinator.SyncFailure.rejected("本机已有其他电脑账本，未合并或覆盖")
        }
        let independent = localLedgers.first(where: { $0.isIndependent })
        if independent != nil { try IndependentLedger.requireUnused(context: context) }
        // Replace only after validating the remote snapshot and checking that no
        // local records were created while pairing awaited the network.
        var saved = false
        defer { if !saved { context.rollback() } }
        if let independent {
            context.delete(independent)
            for category in try context.fetch(FetchDescriptor<CategorySnapshot>()) { context.delete(category) }
        }
        let localAccounts = try context.fetch(FetchDescriptor<AccountSnapshot>())
        let localCategories = try context.fetch(FetchDescriptor<CategorySnapshot>())
        let localTags = try context.fetch(FetchDescriptor<TagSnapshot>())
        var accountsByID = Dictionary(uniqueKeysWithValues: localAccounts.map { ($0.id, $0) })
        let categoriesByID = Dictionary(uniqueKeysWithValues: localCategories.map { ($0.id, $0) })
        let tagsByID = Dictionary(uniqueKeysWithValues: localTags.map { ($0.id, $0) })
        let accountIDs = Set(accounts.map(\.id))
        let tagIDs = Set(tags.map(\.id))
        let renamedAccountIDs = accounts.filter {
            accountsByID[$0.id]?.name != $0.name || accountsByID[$0.id]?.cardLast4 != $0.cardLast4
        }.map { Optional($0.id) }
        let renamedCategoryIDs = categories.filter { categoriesByID[$0.id]?.fullPath != $0.fullPath }.map { Optional($0.id) }
        // Retain missing records as unavailable so historical references survive.
        for local in localAccounts where !accountIDs.contains(local.id) { local.isArchived = true }
        for local in localCategories where !categoryIDs.contains(local.id) { local.isArchived = true }
        for local in localTags where !tagIDs.contains(local.id) { local.isArchived = true }
        for (index, remote) in accounts.enumerated() {
            let local = accountsByID[remote.id] ?? AccountSnapshot(id: remote.id, name: remote.name,
                currencyCode: remote.currencyCode, symbolName: accountSymbol(remote.type))
            if accountsByID[remote.id] == nil { context.insert(local) }
            accountsByID[remote.id] = local
            local.name = remote.name
            local.currencyCode = remote.currencyCode
            local.cardLast4 = remote.cardLast4
            local.cardNetwork = remote.cardNetwork
            local.accountType = remote.type
            local.symbolName = accountSymbol(remote.type)
            local.isArchived = remote.archivedAt != nil
            local.sortOrder = index
            local.detailsJSON = try JSONEncoder().encode(remote)
        }
        for remote in categories {
            guard let kind = TransactionKind(rawValue: remote.type), kind != .transfer else { continue }
            let local = categoriesByID[remote.id] ?? CategorySnapshot(id: remote.id, name: remote.name,
                fullPath: remote.fullPath, kind: kind, symbolName: "tag.fill")
            if categoriesByID[remote.id] == nil { context.insert(local) }
            local.name = remote.name
            local.fullPath = remote.fullPath
            local.kindRaw = kind.rawValue
            local.parentID = remote.parentID
            local.isLeaf = remote.isLeaf
            local.isArchived = remote.archivedAt != nil
            local.sortOrder = remote.sortOrder
            local.iconKey = remote.iconKey
            local.color = remote.color
            local.detailsJSON = try JSONEncoder().encode(remote)
        }
        for remote in tags {
            let local = tagsByID[remote.id] ?? TagSnapshot(id: remote.id, name: remote.name, isBusiness: remote.isBusiness)
            if tagsByID[remote.id] == nil { context.insert(local) }
            local.name = remote.name
            local.isBusiness = remote.isBusiness
            local.isArchived = false
        }
        // Update only cached display labels affected by reference changes;
        // financial facts and pending phone edits retain their stable IDs.
        if !renamedAccountIDs.isEmpty || !renamedCategoryIDs.isEmpty {
            let affected = try context.fetch(FetchDescriptor<CapturedTransaction>(predicate: #Predicate {
                renamedAccountIDs.contains($0.sourceAccountID) ||
                renamedAccountIDs.contains($0.destinationAccountID) ||
                renamedCategoryIDs.contains($0.categoryID)
            }))
            let names = accountsByID.mapValues(\.displayName)
            let paths = Dictionary(uniqueKeysWithValues: categories.map { ($0.id, $0.fullPath) })
            for transaction in affected {
                if let id = transaction.sourceAccountID, let name = names[id] { transaction.sourceAccountName = name }
                if let id = transaction.destinationAccountID, let name = names[id] { transaction.destinationAccountName = name }
                if let id = transaction.categoryID, let path = paths[id] { transaction.categoryPath = path }
            }
        }
        let currencyData = try JSONEncoder().encode(currencies)
        let local: LedgerSnapshot
        if let existing = localLedgers.first(where: { !$0.isIndependent }) {
            local = existing
            local.name = ledger.name
            local.reportingCurrency = ledger.reportingCurrency
            local.timezone = timezone
            local.revision = snapshot.revision
            local.currenciesJSON = currencyData
        } else {
            local = LedgerSnapshot(id: ledger.id, name: ledger.name, reportingCurrency: ledger.reportingCurrency,
                timezone: timezone, revision: snapshot.revision, currenciesJSON: currencyData)
            context.insert(local)
        }
        if let profile = snapshot.profile {
            local.userProfileJSON = try JSONEncoder().encode(profile)
        }
        try context.save()
        saved = true
    }

    static func refreshAvatar(context: ModelContext, credentials: VestryCredentials) async throws {
        guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first,
              let profile = ledger.userProfile else { return }
        guard let url = profile.avatarURL else {
            if ledger.avatarImageData != nil || ledger.avatarImageURL != nil {
                ledger.avatarImageData = nil
                ledger.avatarImageURL = nil
                try context.save()
            }
            return
        }
        if ledger.avatarImageURL == url && ledger.avatarImageData != nil { return }
        let data = try await VestryAPIClient.shared.avatarData(url, credentials: credentials)
        ledger.avatarImageData = data
        ledger.avatarImageURL = url
        try context.save()
    }

    private static func accountSymbol(_ type: String) -> String {
        switch type {
        case "credit_card": "creditcard.fill"
        case "liability": "creditcard"
        default: "building.columns.fill"
        }
    }
}
