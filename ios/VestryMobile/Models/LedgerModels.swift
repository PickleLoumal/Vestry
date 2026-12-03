import Foundation
import SwiftData

enum TransactionKind: String, Codable, CaseIterable, Identifiable {
    case expense
    case income
    case transfer

    var id: String { rawValue }

    var title: String {
        switch self {
        case .expense: "支出"
        case .income: "收入"
        case .transfer: "转账"
        }
    }

    var symbol: String {
        switch self {
        case .expense: "arrow.up.right"
        case .income: "arrow.down.left"
        case .transfer: "arrow.left.arrow.right"
        }
    }
}

enum TransactionSyncState: String, Codable, CaseIterable {
    case local
    case queued
    case syncing
    case posted
    case needsReview
    case conflict

    var title: String {
        switch self {
        case .local: "仅在本机"
        case .queued: "等待电脑"
        case .syncing: "正在同步"
        case .posted: "已入账"
        case .needsReview: "需要处理"
        case .conflict: "存在冲突"
        }
    }

    var systemImage: String {
        switch self {
        case .local: "iphone"
        case .queued: "clock.arrow.circlepath"
        case .syncing: "arrow.trianglehead.2.clockwise.rotate.90"
        case .posted: "checkmark.circle.fill"
        case .needsReview: "exclamationmark.triangle.fill"
        case .conflict: "arrow.triangle.branch"
        }
    }
}

@Model
final class CapturedTransaction {
    @Attribute(.unique) var captureID: UUID
    @Attribute(.unique) var idempotencyKey: String
    var remoteTransactionID: String?
    var remoteJournalEntryID: String?
    var remoteLedgerID: String?
    // Preserve the complete desktop projection, including fields the current
    // capture form cannot edit. Never round canonical money on the wire.
    var remotePayloadData: Data?
    var remoteAmountDecimal: String?
    var remoteReadOnly: Bool = false
    var remoteDeleted: Bool = false
    var pendingOperationData: Data?
    var pendingOperationRevision: Int?
    var pendingOperationMethod: String?
    var pendingOperationPath: String?
    var additionalTags: [String] = []

    var kindRaw: String
    var amountMinorUnits: Int64
    var currencyCode: String
    var descriptionText: String
    var transactionDate: Date

    var sourceAccountID: String?
    var sourceAccountName: String
    var destinationAccountID: String?
    var destinationAccountName: String?
    var categoryID: String?
    var categoryPath: String?
    var businessTag: String?
    var note: String

    @Attribute(.externalStorage) var receiptImageData: Data?
    var receiptFilename: String?

    var aiSummary: String?
    var aiMerchant: String?
    var aiConfidence: Double?
    var duplicateRisk: Bool

    var syncStateRaw: String
    var revision: Int
    var lastSyncError: String?
    var isTombstoned: Bool
    var createdAt: Date
    var updatedAt: Date

    init(
        captureID: UUID = UUID(),
        kind: TransactionKind,
        amountMinorUnits: Int64,
        currencyCode: String,
        descriptionText: String,
        transactionDate: Date,
        sourceAccountID: String?,
        sourceAccountName: String,
        destinationAccountID: String? = nil,
        destinationAccountName: String? = nil,
        categoryID: String? = nil,
        categoryPath: String? = nil,
        businessTag: String? = nil,
        note: String = "",
        receiptImageData: Data? = nil,
        receiptFilename: String? = nil,
        aiSummary: String? = nil,
        aiMerchant: String? = nil,
        aiConfidence: Double? = nil,
        duplicateRisk: Bool = false,
        syncState: TransactionSyncState = .queued,
        createdAt: Date = .now
    ) {
        self.captureID = captureID
        self.idempotencyKey = "mobile:\(captureID.uuidString.lowercased())"
        self.kindRaw = kind.rawValue
        self.amountMinorUnits = amountMinorUnits
        self.currencyCode = currencyCode.uppercased()
        self.descriptionText = descriptionText
        self.transactionDate = transactionDate
        self.sourceAccountID = sourceAccountID
        self.sourceAccountName = sourceAccountName
        self.destinationAccountID = destinationAccountID
        self.destinationAccountName = destinationAccountName
        self.categoryID = categoryID
        self.categoryPath = categoryPath
        self.businessTag = businessTag
        self.note = note
        self.receiptImageData = receiptImageData
        self.receiptFilename = receiptFilename
        self.aiSummary = aiSummary
        self.aiMerchant = aiMerchant
        self.aiConfidence = aiConfidence
        self.duplicateRisk = duplicateRisk
        self.syncStateRaw = syncState.rawValue
        self.revision = 1
        self.isTombstoned = false
        self.createdAt = createdAt
        self.updatedAt = createdAt
    }

    var kind: TransactionKind {
        get { TransactionKind(rawValue: kindRaw) ?? .expense }
        set { kindRaw = newValue.rawValue }
    }

    var syncState: TransactionSyncState {
        get { TransactionSyncState(rawValue: syncStateRaw) ?? .local }
        set { syncStateRaw = newValue.rawValue }
    }

    var decimalAmount: Decimal {
        remoteAmountDecimal.flatMap { Decimal(string: $0, locale: Locale(identifier: "en_US_POSIX")) }
            ?? Decimal(amountMinorUnits) / 100
    }

    var signedAmountMinorUnits: Int64 {
        kind == .expense ? -amountMinorUnits : amountMinorUnits
    }

    func markChanged() {
        revision += 1
        updatedAt = .now
        lastSyncError = nil
        syncState = .queued
    }
}

@Model
final class AccountSnapshot {
    @Attribute(.unique) var id: String
    var name: String
    var currencyCode: String
    var symbolName: String
    var cardLast4: String?
    var isArchived: Bool
    var sortOrder: Int
    var openingBalanceCents: Int64?
    var openingBalanceDate: Date?
    var accountType: String = "asset"
    var cardNetwork: String = "generic"
    var detailsJSON: Data?

    init(
        id: String,
        name: String,
        currencyCode: String,
        symbolName: String,
        cardLast4: String? = nil,
        isArchived: Bool = false,
        sortOrder: Int = 0
    ) {
        self.id = id
        self.name = name
        self.currencyCode = currencyCode
        self.symbolName = symbolName
        self.cardLast4 = cardLast4
        self.isArchived = isArchived
        self.sortOrder = sortOrder
    }

    var displayName: String {
        guard let cardLast4, !cardLast4.isEmpty else { return name }
        return "\(name) • \(cardLast4)"
    }
}

@Model
final class CategorySnapshot {
    @Attribute(.unique) var id: String
    var name: String
    var fullPath: String
    var kindRaw: String
    var symbolName: String
    var isLeaf: Bool
    var sortOrder: Int
    var parentID: String?
    var isArchived: Bool = false
    var iconKey: String?
    var color: String?
    var detailsJSON: Data?

    init(
        id: String,
        name: String,
        fullPath: String,
        kind: TransactionKind,
        symbolName: String,
        isLeaf: Bool = true,
        sortOrder: Int = 0
    ) {
        self.id = id
        self.name = name
        self.fullPath = fullPath
        self.kindRaw = kind.rawValue
        self.symbolName = symbolName
        self.isLeaf = isLeaf
        self.sortOrder = sortOrder
    }

    var kind: TransactionKind {
        TransactionKind(rawValue: kindRaw) ?? .expense
    }
}

@Model
final class TagSnapshot {
    @Attribute(.unique) var id: String
    var name: String
    var isBusiness: Bool
    var isArchived: Bool = false

    init(id: String, name: String, isBusiness: Bool) {
        self.id = id
        self.name = name
        self.isBusiness = isBusiness
    }
}

struct UserProfileSnapshot: Codable, Sendable {
    let username: String
    let displayName: String?
    let avatarURL: String?

    enum CodingKeys: String, CodingKey {
        case username
        case displayName = "display_name", avatarURL = "avatar_url"
    }

    var name: String { displayName ?? username }
}

@Model
final class LedgerSnapshot {
    @Attribute(.unique) var id: String
    var name: String
    var reportingCurrency: String
    var timezone: String
    var revision: Int64
    var transactionRevision: Int64?
    var isIndependent: Bool = false
    var currenciesJSON: Data
    var userProfileJSON: Data?
    var avatarImageURL: String?
    @Attribute(.externalStorage) var avatarImageData: Data?

    var userProfile: UserProfileSnapshot? {
        userProfileJSON.flatMap { try? JSONDecoder().decode(UserProfileSnapshot.self, from: $0) }
    }

    init(id: String, name: String, reportingCurrency: String, timezone: String,
         revision: Int64, currenciesJSON: Data) {
        self.id = id
        self.name = name
        self.reportingCurrency = reportingCurrency
        self.timezone = timezone
        self.revision = revision
        self.currenciesJSON = currenciesJSON
    }
}


/// Signed movements in a phone-owned account. Cents use the same exact storage
/// convention as CapturedTransaction, including whole-unit currencies.
@Model
final class LocalPosting {
    var transactionID: UUID
    var accountID: String
    var date: Date
    var amountCents: Int64

    init(transactionID: UUID, accountID: String, date: Date, amountCents: Int64) {
        self.transactionID = transactionID
        self.accountID = accountID
        self.date = date
        self.amountCents = amountCents
    }
}

@Model
final class MonthlyBudget {
    @Attribute(.unique) var budgetKey: String
    var month: String
    var categoryID: String?
    var limitCents: Int64

    init(month: String, categoryID: String?, limitCents: Int64) {
        self.month = month
        self.categoryID = categoryID
        self.limitCents = limitCents
        self.budgetKey = Self.key(month: month, categoryID: categoryID)
    }

    static func key(month: String, categoryID: String?) -> String {
        month + "/" + (categoryID ?? "")
    }
}

extension LedgerSnapshot {
    var calendar: Calendar {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: timezone) ?? .current
        return calendar
    }

    func monthKey(_ date: Date) -> String {
        let components = calendar.dateComponents([.year, .month], from: date)
        return String(format: "%04d-%02d", components.year!, components.month!)
    }
}
