import Foundation
import SwiftData

/// Text and screenshots use the existing, non-writing AI endpoint. Its cloud
/// user token is independent of the narrowly scoped computer pairing token.
@MainActor
enum TransactionIntakeService {
    struct Image: Sendable {
        let data: Data
        let mimeType: String
    }

    struct Result: Decodable, Sendable {
        let type: TransactionKind
        let amountDecimal: String
        let currency: String?
        let description: String
        let date: String
        let sourceAccountID: String?
        let destinationAccountID: String?
        let categoryID: String?
        let issues: [String]
        enum CodingKeys: String, CodingKey {
            case type, currency, description, date, issues
            case amountDecimal = "amount_decimal", sourceAccountID = "source_account_id"
            case destinationAccountID = "destination_account_id", categoryID = "category_id"
        }

        func draft(timezone: String) throws -> TransactionDraft {
            guard let amount = Decimal(string: amountDecimal, locale: Locale(identifier: "en_US_POSIX")),
                  let units = MoneyInput.minorUnits(from: NSDecimalNumber(decimal: amount).stringValue) else {
                throw SyncCoordinator.SyncFailure.rejected("金额超出手机当前支持的精度，请手动核对")
            }
            let formatter = DateFormatter()
            formatter.locale = Locale(identifier: "en_US_POSIX")
            formatter.calendar = Calendar(identifier: .gregorian)
            formatter.timeZone = TimeZone(identifier: timezone)
            formatter.dateFormat = "yyyy-MM-dd"
            formatter.isLenient = false
            guard let parsedDate = formatter.date(from: date), formatter.string(from: parsedDate) == date else {
                throw SyncCoordinator.SyncFailure.rejected("无法识别流水日期")
            }
            // Missing currency/account stays missing, never inherit the
            // currently selected form account for an ambiguous screenshot.
            return TransactionDraft(kind: type, amountText: MoneyInput.text(from: units),
                currencyCode: currency ?? "", descriptionText: description,
                transactionDate: parsedDate, sourceAccountID: sourceAccountID,
                destinationAccountID: destinationAccountID, categoryID: categoryID)
        }
    }

    static func parse(text: String?, images: [Image] = [], context: ModelContext,
                      credentials: VestryCredentials, now: Date = .now,
                      client: VestryAPIClient = .shared) async throws -> Result {
        guard credentials.baseURL.scheme == "https",
              !credentials.accessToken.hasPrefix("vestry-device.") else {
            throw SyncCoordinator.SyncFailure.rejected("识别需要独立的云端登录；电脑配对授权仅用于账本同步")
        }
        let cleaned = text?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
        // The shared server contract owns input size, media validation and
        // extraction rules; do not implement a second validator here.
        guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first else {
            throw SyncCoordinator.SyncFailure.rejected("请先同步账户和分类")
        }
        let accounts = try context.fetch(FetchDescriptor<AccountSnapshot>()).filter { !$0.isArchived && !$0.id.hasPrefix("preview-") }
        let categories = try context.fetch(FetchDescriptor<CategorySnapshot>()).filter { !$0.isArchived && !$0.id.hasPrefix("preview-") }
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "en_US_POSIX")
        formatter.calendar = Calendar(identifier: .gregorian)
        formatter.timeZone = TimeZone(identifier: ledger.timezone)
        formatter.dateFormat = "yyyy-MM-dd"
        let payload = Request(text: cleaned.isEmpty ? nil : cleaned,
            images: images.map { "data:\($0.mimeType);base64,\($0.data.base64EncodedString())" },
            context: .init(accounts: accounts.map { .init(id: $0.id, name: $0.name, currency: $0.currencyCode, card_last4: $0.cardLast4) },
                categories: categories.map { .init(id: $0.id, name: $0.name, full_path: $0.fullPath, type: $0.kindRaw) },
                timezone: ledger.timezone, as_of: formatter.string(from: now), default_currency: ledger.reportingCurrency))
        return try await client.send("/transactions/parse", method: "POST", body: payload, credentials: credentials)
    }

    private struct Request: Encodable, Sendable {
        let text: String?
        let images: [String]
        let context: Context
        struct Context: Encodable, Sendable {
            let accounts: [Account]
            let categories: [Category]
            let timezone: String
            let as_of: String
            let default_currency: String
        }
        struct Account: Encodable, Sendable {
            let id: String
            let name: String
            let currency: String
            let card_last4: String?
        }
        struct Category: Encodable, Sendable {
            let id: String
            let name: String
            let full_path: String
            let type: String
        }
    }
}
