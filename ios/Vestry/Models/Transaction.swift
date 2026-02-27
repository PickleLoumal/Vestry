import Foundation

struct TransactionResponse: Decodable, Identifiable {
    let id: String
    let type: String // "expense" | "income" | "transfer"
    let amount: Decimal
    let description: String?
    let date: String // "YYYY-MM-DD"
    let sourceAccountId: String
    let destinationAccountId: String?
    let categoryId: String?
    let createdAt: String
}

struct TransactionCreateRequest: Encodable {
    let type: String
    let amount: Decimal
    let description: String
    let date: String
    let sourceAccountId: String
    let destinationAccountId: String?
    let categoryId: String?
}

struct TransactionListResponse: Decodable {
    let items: [TransactionResponse]
    let total: Int
    let page: Int
    let size: Int
    let pages: Int
}
