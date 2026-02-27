import Foundation
import Security

final class KeychainService {
    static let shared = KeychainService()
    
    private init() {}
    
    enum KeychainError: Error {
        case unhandledError(status: OSStatus)
        case notFound
    }
    
    func save(key: String, data: Data) throws {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: key,
            kSecValueData as String: data
        ]
        
        SecItemDelete(query as CFDictionary)
        
        let status = SecItemAdd(query as CFDictionary, nil)
        guard status == errSecSuccess else {
            throw KeychainError.unhandledError(status: status)
        }
    }
    
    func load(key: String) throws -> Data? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: key,
            kSecReturnData as String: kCFBooleanTrue!,
            kSecMatchLimit as String: kSecMatchLimitOne
        ]
        
        var dataTypeRef: AnyObject?
        let status = SecItemCopyMatching(query as CFDictionary, &dataTypeRef)
        
        if status == errSecItemNotFound {
            return nil
        }
        
        guard status == errSecSuccess else {
            throw KeychainError.unhandledError(status: status)
        }
        
        return dataTypeRef as? Data
    }
    
    func delete(key: String) throws {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: key
        ]
        
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainError.unhandledError(status: status)
        }
    }
    
    func saveToken(_ token: String) throws {
        guard let data = token.data(using: .utf8) else { return }
        try save(key: "vestry_api_token", data: data)
    }
    
    func getToken() throws -> String? {
        guard let data = try load(key: "vestry_api_token") else { return nil }
        return String(data: data, encoding: .utf8)
    }
    
    func saveBaseURL(_ url: String) throws {
        guard let data = url.data(using: .utf8) else { return }
        try save(key: "vestry_base_url", data: data)
    }
    
    func getBaseURL() throws -> String? {
        guard let data = try load(key: "vestry_base_url") else { return nil }
        return String(data: data, encoding: .utf8)
    }
}
