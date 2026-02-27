import Foundation

actor TransactionService {
    static let shared = TransactionService()
    
    private init() {}
    
    func list(ledgerId: String, page: Int = 1, size: Int = 50) async throws -> TransactionListResponse {
        return try await APIClient.shared.request(endpoint: "/ledgers/\(ledgerId)/transactions?page=\(page)&size=\(size)")
    }
}
