import Foundation
import Observation

@Observable
final class TransactionFormViewModel {
    var type: String = "expense"
    var amount: String = ""
    var description: String = ""
    var date: Date = Date()
    var isSaving: Bool = false
    var errorMessage: String? = nil
    
    func saveTransaction(ledgerId: String) async {
        isSaving = true
        errorMessage = nil
        
        let formatter = DateFormatter()
        formatter.dateFormat = "yyyy-MM-dd"
        let dateString = formatter.string(from: date)
        
        guard let decimalAmount = Decimal(string: amount) else {
            errorMessage = "Invalid amount"
            isSaving = false
            return
        }
        
        let request = TransactionCreateRequest(
            type: type,
            amount: decimalAmount,
            description: description,
            date: dateString,
            sourceAccountId: "TODO", // Placeholder until AccountService is ready
            destinationAccountId: nil,
            categoryId: nil
        )
        
        do {
            // Placeholder: The actual API call for creating transaction would be here
            // try await TransactionService.shared.create(ledgerId: ledgerId, request: request)
            isSaving = false
        } catch {
            errorMessage = error.localizedDescription
            isSaving = false
        }
    }
}
