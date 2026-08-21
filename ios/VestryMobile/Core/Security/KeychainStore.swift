import Foundation
import Security

enum KeychainStore {
    private static let service = "com.vestry.mobile"

    static func set(_ value: String, for key: String) throws {
        let data = Data(value.utf8)
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
        ]
        SecItemDelete(query as CFDictionary)

        var insert = query
        insert[kSecValueData as String] = data
        insert[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(insert as CFDictionary, nil)
        guard status == errSecSuccess else {
            throw KeychainFailure.unexpectedStatus(status)
        }
    }

    static func string(for key: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var result: AnyObject?
        guard SecItemCopyMatching(query as CFDictionary, &result) == errSecSuccess,
              let data = result as? Data
        else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func remove(_ key: String) throws {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: service,
            kSecAttrAccount as String: key,
        ]
        let status = SecItemDelete(query as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainFailure.unexpectedStatus(status)
        }
    }

    enum KeychainFailure: LocalizedError {
        case unexpectedStatus(OSStatus)

        var errorDescription: String? {
            switch self {
            case let .unexpectedStatus(status): "Keychain error \(status)"
            }
        }
    }
}

struct VestryCredentials: Sendable {
    let baseURL: URL
    let accessToken: String
    let accountEmail: String

    static var current: VestryCredentials? {
        guard let rawURL = KeychainStore.string(for: "server_url"),
              let baseURL = URL(string: rawURL),
              let accessToken = KeychainStore.string(for: "access_token"),
              !accessToken.isEmpty
        else { return nil }
        return VestryCredentials(
            baseURL: baseURL,
            accessToken: accessToken,
            accountEmail: KeychainStore.string(for: "account_email") ?? "Vestry 用户"
        )
    }

    static func save(baseURL: URL, accessToken: String, accountEmail: String) throws {
        try KeychainStore.set(baseURL.absoluteString, for: "server_url")
        try KeychainStore.set(accessToken, for: "access_token")
        try KeychainStore.set(accountEmail, for: "account_email")
    }

    static func clear() throws {
        try KeychainStore.remove("server_url")
        try KeychainStore.remove("access_token")
        try KeychainStore.remove("account_email")
    }
}
