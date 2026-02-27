import Foundation

actor LedgerService {
    static let shared = LedgerService()
    
    private init() {}
    
    func list() async throws -> [LedgerResponse] {
        let response: [LedgerResponse] = try await APIClient.shared.request(endpoint: "/ledgers/")
        return response
    }
}
