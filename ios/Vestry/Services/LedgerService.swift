import Foundation

actor LedgerService {
    static let shared = LedgerService()
    
    private init() {}
    
    func list() async throws -> [LedgerResponse] {
        let response: LedgerListResponse = try await APIClient.shared.request(endpoint: "/ledgers")
        return response.items
    }
}
