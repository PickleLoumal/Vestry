import SwiftUI
import Observation

@Observable
final class AppState {
    var isConfigured: Bool = false
    var selectedLedgerId: String? = UserDefaults.standard.string(forKey: "selectedLedgerId") {
        didSet {
            if let id = selectedLedgerId {
                UserDefaults.standard.set(id, forKey: "selectedLedgerId")
            } else {
                UserDefaults.standard.removeObject(forKey: "selectedLedgerId")
            }
        }
    }
    
    init() {
        checkConfiguration()
    }
    
    func checkConfiguration() {
        if let baseUrl = try? KeychainService.shared.getBaseURL(), !baseUrl.isEmpty,
           let token = try? KeychainService.shared.getToken(), !token.isEmpty {
            isConfigured = true
        } else {
            isConfigured = false
        }
    }
}
