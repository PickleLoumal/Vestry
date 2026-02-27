import Foundation
import Observation

@Observable
final class SettingsViewModel {
    var baseUrl: String = "http://127.0.0.1:8000"
    var token: String = ""
    var isChecking: Bool = false
    var errorMessage: String? = nil
    var successMessage: String? = nil
    
    var ledgers: [LedgerResponse] = []
    
    init() {
        if let savedBaseUrl = try? KeychainService.shared.getBaseURL() {
            baseUrl = savedBaseUrl
        }
        if let savedToken = try? KeychainService.shared.getToken() {
            token = savedToken
        }
    }
    
    func saveAndVerify(appState: AppState) async {
        isChecking = true
        errorMessage = nil
        successMessage = nil
        
        do {
            try KeychainService.shared.saveBaseURL(baseUrl)
            try KeychainService.shared.saveToken(token)
            
            try await APIClient.shared.requestNoContent(endpoint: "/health", method: "GET")
            
            successMessage = "Successfully connected!"
            appState.checkConfiguration()
            
            await fetchLedgers()
        } catch {
            errorMessage = error.localizedDescription
            appState.isConfigured = false
        }
        
        isChecking = false
    }
    
    func fetchLedgers() async {
        do {
            let fetchedLedgers = try await LedgerService.shared.list()
            await MainActor.run {
                self.ledgers = fetchedLedgers
            }
        } catch {
            await MainActor.run {
                self.errorMessage = "Failed to fetch ledgers: \(error.localizedDescription)"
            }
        }
    }
    
    func logout(appState: AppState) {
        try? KeychainService.shared.delete(key: "vestry_api_token")
        try? KeychainService.shared.delete(key: "vestry_base_url")
        baseUrl = "http://127.0.0.1:8000"
        token = ""
        ledgers = []
        appState.checkConfiguration()
    }
}
