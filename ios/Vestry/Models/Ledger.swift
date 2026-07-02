import Foundation

struct LedgerResponse: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let reportingCurrency: String
    let createdAt: String?
}

struct LedgerListResponse: Decodable {
    let items: [LedgerResponse]
    let total: Int
}
