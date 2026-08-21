import Foundation

@MainActor
final class BookkeepingAnalysisService {
    static let shared = BookkeepingAnalysisService()

    func analyze(
        draft: TransactionDraft,
        accounts: [AccountSnapshot],
        categories: [CategorySnapshot],
        recent: [CapturedTransaction]
    ) async -> BookkeepingAnalysis? {
        guard draft.amountMinorUnits != nil,
              draft.descriptionText.trimmingCharacters(in: .whitespacesAndNewlines).count >= 2
        else { return nil }

        if let credentials = VestryCredentials.current,
           let remote = try? await remoteAnalysis(draft: draft, credentials: credentials) {
            return remote
        }
        return onDeviceAnalysis(
            draft: draft,
            accounts: accounts,
            categories: categories,
            recent: recent
        )
    }

    private func remoteAnalysis(
        draft: TransactionDraft,
        credentials: VestryCredentials
    ) async throws -> BookkeepingAnalysis {
        let response: SuggestionResponse = try await VestryAPIClient.shared.send(
            "/transactions/suggest-defaults",
            method: "POST",
            body: SuggestionRequest(
                query: draft.descriptionText,
                amount: MoneyInput.text(from: draft.amountMinorUnits ?? 0),
                transactionType: draft.kind.rawValue
            ),
            credentials: credentials
        )
        return BookkeepingAnalysis(
            summary: response.summary,
            merchant: response.suggestedTitle ?? draft.descriptionText,
            suggestedAccountID: response.topAccount?.id,
            suggestedAccountName: response.topAccount?.name,
            suggestedCategoryID: response.topCategory?.id,
            suggestedCategoryPath: response.topCategory?.path,
            suggestedTag: response.suggestedTags
                .compactMap(BusinessTag.init(rawValue:))
                .first?.rawValue,
            confidence: response.overallScore ?? confidenceValue(response.confidence),
            duplicateRisk: false,
            source: .vestryAI
        )
    }

    private func onDeviceAnalysis(
        draft: TransactionDraft,
        accounts: [AccountSnapshot],
        categories: [CategorySnapshot],
        recent: [CapturedTransaction]
    ) -> BookkeepingAnalysis {
        let query = draft.descriptionText.lowercased()
        let categoryKeywords: [(keywords: [String], path: String)] = [
            (["客户", "晚餐", "午餐", "餐厅", "饭"], "餐饮 / 商务餐饮"),
            (["咖啡", "coffee", "arabica"], "餐饮 / 咖啡茶饮"),
            (["的士", "打车", "taxi", "uber"], "交通出行 / 打车"),
            (["停车", "parking"], "交通出行 / 停车费"),
            (["超市", "百佳", "惠康"], "日常生活 / 食品杂货"),
        ]
        let matchedPath = categoryKeywords.first { pair in
            pair.keywords.contains { query.contains($0) }
        }?.path
        let category = categories.first {
            $0.kind == draft.kind && ($0.fullPath == matchedPath || query.contains($0.name.lowercased()))
        }
        let account = accounts.first { $0.id == draft.sourceAccountID } ?? accounts.first
        let amount = draft.amountMinorUnits ?? 0
        let duplicate = recent.contains {
            !$0.isTombstoned
                && $0.amountMinorUnits == amount
                && Calendar.current.isDate($0.transactionDate, inSameDayAs: draft.transactionDate)
                && $0.descriptionText.localizedCaseInsensitiveContains(draft.descriptionText)
        }
        let businessTag = draft.kind == .expense && query.contains("客户")
            ? BusinessTag.dailyExpenses.rawValue
            : nil
        let merchant = draft.descriptionText
            .replacingOccurrences(of: "客户", with: "")
            .replacingOccurrences(of: "晚餐", with: "")
            .trimmingCharacters(in: .whitespacesAndNewlines)

        return BookkeepingAnalysis(
            summary: category == nil ? "已完成本机账务检查，可继续选择分类。" : "已根据描述与本机账务快照匹配账户和叶子分类。",
            merchant: merchant.isEmpty ? draft.descriptionText : merchant,
            suggestedAccountID: account?.id,
            suggestedAccountName: account?.displayName,
            suggestedCategoryID: category?.id,
            suggestedCategoryPath: category?.fullPath,
            suggestedTag: businessTag,
            confidence: category == nil ? 0.64 : 0.88,
            duplicateRisk: duplicate,
            source: .onDevice
        )
    }

    private func confidenceValue(_ value: String) -> Double {
        switch value {
        case "high": 0.92
        case "medium": 0.76
        case "low": 0.52
        default: 0
        }
    }

    private struct SuggestionRequest: Encodable, Sendable {
        let query: String
        let amount: String
        let transactionType: String

        enum CodingKeys: String, CodingKey {
            case query, amount
            case transactionType = "transaction_type"
        }
    }

    private struct SuggestionResponse: Decodable, Sendable {
        let summary: String
        let confidence: String
        let topAccount: RankedAccount?
        let topCategory: RankedCategory?
        let suggestedTags: [String]
        let suggestedTitle: String?
        let overallScore: Double?

        enum CodingKeys: String, CodingKey {
            case summary, confidence
            case topAccount = "top_account"
            case topCategory = "top_category"
            case suggestedTags = "suggested_tags"
            case suggestedTitle = "suggested_title"
            case overallScore = "overall_score"
        }
    }

    private struct RankedAccount: Decodable, Sendable {
        let id: String
        let name: String
    }

    private struct RankedCategory: Decodable, Sendable {
        let id: String
        let path: String
    }
}
