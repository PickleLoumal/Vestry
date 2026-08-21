import Foundation

struct BookkeepingAnalysis: Equatable, Sendable {
    var summary: String
    var merchant: String
    var suggestedAccountID: String?
    var suggestedAccountName: String?
    var suggestedCategoryID: String?
    var suggestedCategoryPath: String?
    var suggestedTag: String?
    var confidence: Double
    var duplicateRisk: Bool
    var source: Source

    enum Source: String, Sendable {
        case vestryAI
        case onDevice

        var title: String {
            switch self {
            case .vestryAI: "Vestry AI 已分析"
            case .onDevice: "本机已分析"
            }
        }
    }
}
