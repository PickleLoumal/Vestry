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
        let update = SecItemUpdate(query as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        if update == errSecSuccess { return }
        guard update == errSecItemNotFound else { throw KeychainFailure.unexpectedStatus(update) }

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

struct VestryCredentials: Codable, Sendable {
    var baseURL: URL
    let accessToken: String
    let accountEmail: String
    var certificateSHA256: String?
    var ledgerID: String?
    var actor: String?

    static var current: VestryCredentials? {
        if let data = KeychainStore.string(for: "binding")?.data(using: .utf8),
           let binding = try? JSONDecoder().decode(Self.self, from: data) {
            return binding
        }
        return nil
    }

    static func clear() throws {
        try KeychainStore.remove("binding")
        try KeychainStore.remove("server_url")
        try KeychainStore.remove("access_token")
        try KeychainStore.remove("account_email")
    }

    func persist() throws {
        try KeychainStore.set(String(decoding: JSONEncoder().encode(self), as: UTF8.self), for: "binding")
    }
}

struct ComputerPairing: Decodable, Sendable {
    let version: Int
    let baseURL: URL
    let accessToken: String
    let certificateSHA256: String
    let actor: String
    let computerName: String

    enum CodingKeys: String, CodingKey {
        case version, actor
        case baseURL = "base_url", accessToken = "access_token"
        case certificateSHA256 = "certificate_sha256", computerName = "computer_name"
    }

    static func decode(_ text: String) throws -> Self {
        guard text.utf8.count <= 16_384,
              let pairing = try? JSONDecoder().decode(Self.self, from: Data(text.utf8)),
              (try? pairing.credentials()) != nil
        else { throw PairingError.invalidCode }
        return pairing
    }

    enum PairingError: LocalizedError {
        case invalidCode
        var errorDescription: String? { "这不是有效的 Vestry 电脑绑定二维码或连接文件。" }
    }

    func credentials() throws -> VestryCredentials {
        guard version == 1, baseURL.scheme == "https", baseURL.host != nil,
              baseURL.user == nil, baseURL.password == nil,
              baseURL.query == nil, baseURL.fragment == nil,
              baseURL.path.isEmpty || baseURL.path == "/",
              certificateSHA256.count == 64,
              certificateSHA256.allSatisfy({ $0.isHexDigit }),
              accessToken.hasPrefix("vestry-device."), UUID(uuidString: actor) != nil
        else { throw VestryAPIClient.APIError.invalidURL }
        return VestryCredentials(baseURL: baseURL, accessToken: accessToken,
                                 accountEmail: computerName, certificateSHA256: certificateSHA256.lowercased(),
                                 actor: actor)
    }
}
