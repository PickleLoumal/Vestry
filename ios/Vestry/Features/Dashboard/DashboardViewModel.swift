import Foundation
import Observation

@Observable
final class DashboardViewModel {
    var netWorth: NetWorthResponse? = nil
    var isLoading: Bool = false
    var errorMessage: String? = nil
    
    func fetchNetWorth(ledgerId: String) async {
        isLoading = true
        errorMessage = nil
        
        do {
            let response: NetWorthResponse = try await APIClient.shared.request(endpoint: "/ledgers/\(ledgerId)/analytics/net-worth")
            await MainActor.run {
                self.netWorth = response
                self.isLoading = false
            }
        } catch {
            await MainActor.run {
                self.errorMessage = error.localizedDescription
                self.isLoading = false
            }
        }
    }
}
