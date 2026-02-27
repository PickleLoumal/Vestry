import Foundation
import Observation

@Observable
final class TransactionListViewModel {
    var transactions: [TransactionResponse] = []
    var isLoading: Bool = false
    var errorMessage: String? = nil
    var currentPage: Int = 1
    var hasMore: Bool = true
    
    func fetchTransactions(ledgerId: String, refresh: Bool = false) async {
        if refresh {
            currentPage = 1
            hasMore = true
        }
        
        guard !isLoading && hasMore else { return }
        
        isLoading = true
        errorMessage = nil
        
        do {
            let response = try await TransactionService.shared.list(ledgerId: ledgerId, page: currentPage)
            await MainActor.run {
                if refresh {
                    self.transactions = response.items
                } else {
                    self.transactions.append(contentsOf: response.items)
                }
                self.currentPage += 1
                self.hasMore = response.page < response.pages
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
