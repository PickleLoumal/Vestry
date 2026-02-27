import Foundation

struct LedgerResponse: Decodable, Identifiable, Hashable {
    let id: String
    let name: String
    let baseCurrency: String
    let createdAt: String
    let updatedAt: String?
}

struct LedgerListResponse: Decodable {
    let ledgers: [LedgerResponse]
}
