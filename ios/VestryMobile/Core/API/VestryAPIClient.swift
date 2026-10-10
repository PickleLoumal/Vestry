import Foundation
import CryptoKit
import Security

actor VestryAPIClient {
    static let shared = VestryAPIClient()

    private let session: URLSession
    private var pairedSessions: [String: URLSession] = [:]

    init(session: URLSession = .shared) {
        self.session = session
    }

    func send<Response: Decodable & Sendable, Body: Encodable & Sendable>(
        _ path: String,
        method: String,
        body: Body,
        credentials: VestryCredentials
    ) async throws -> Response {
        var request = try request(path, method: method, credentials: credentials)
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        request.httpBody = try encoder.encode(body)
        return try await perform(request, credentials: credentials)
    }

    func send<Response: Decodable & Sendable>(
        _ path: String,
        method: String,
        credentials: VestryCredentials
    ) async throws -> Response {
        try await perform(request(path, method: method, credentials: credentials), credentials: credentials)
    }

    func send<Response: Decodable & Sendable>(
        _ path: String, method: String, encodedBody: Data?, credentials: VestryCredentials
    ) async throws -> Response {
        var request = try request(path, method: method, credentials: credentials)
        request.httpBody = encodedBody
        return try await perform(request, credentials: credentials)
    }

    private func request(
        _ path: String,
        method: String,
        credentials: VestryCredentials
    ) throws -> URLRequest {
        let normalizedPath = path.hasPrefix("/") ? String(path.dropFirst()) : path
        guard let url = URL(string: normalizedPath, relativeTo: credentials.baseURL.appending(path: "/"))?.absoluteURL,
              url.host == credentials.baseURL.host, url.port == credentials.baseURL.port,
              url.scheme == credentials.baseURL.scheme else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = path == "/transactions/parse" ? 95 : 30
        request.httpShouldHandleCookies = false
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer \(credentials.accessToken)", forHTTPHeaderField: "Authorization")
        request.setValue("1", forHTTPHeaderField: "X-Vestry-User")
        return request
    }

    private func perform<Response: Decodable>(_ request: URLRequest, credentials: VestryCredentials) async throws -> Response {
        let data = try await responseData(request, credentials: credentials)
        do {
            return try JSONDecoder().decode(Response.self, from: data)
        } catch {
            throw APIError.decoding(error)
        }
    }

    func avatarData(_ avatarURL: String, credentials: VestryCredentials) async throws -> Data {
        if avatarURL.hasPrefix("/uploads/avatars/") {
            return try await responseData(request("/sync/avatar", method: "GET", credentials: credentials),
                                          credentials: credentials)
        }
        guard let url = URL(string: avatarURL), url.scheme == "https" else { throw APIError.invalidURL }
        // External profile images use ordinary HTTPS without the device grant.
        let (data, response) = try await session.data(from: url)
        guard let http = response as? HTTPURLResponse, (200 ..< 300).contains(http.statusCode) else {
            throw APIError.invalidResponse
        }
        return data
    }

    private func responseData(_ request: URLRequest, credentials: VestryCredentials) async throws -> Data {
        let transport: URLSession
        if let pin = credentials.certificateSHA256 {
            // TLS challenges are connection-scoped, not request-scoped. A new
            // pairing/pin must never reuse a previously trusted connection.
            let identity = credentials.baseURL.absoluteString + "#" + pin
            if let existing = pairedSessions[identity] {
                transport = existing
            } else {
                if pairedSessions.count >= 4, let oldest = pairedSessions.keys.sorted().first {
                    pairedSessions.removeValue(forKey: oldest)?.finishTasksAndInvalidate()
                }
                transport = URLSession(configuration: .ephemeral)
                pairedSessions[identity] = transport
            }
        } else {
            transport = session
        }
        let (data, response) = try await transport.data(for: request, delegate: DeviceTrustDelegate(credentials: credentials))
        guard let http = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        guard (200 ..< 300).contains(http.statusCode) else {
            let detail = (try? JSONDecoder().decode(ErrorEnvelope.self, from: data).detail)
            throw APIError.server(status: http.statusCode, detail: detail)
        }
        return data
    }

    enum APIError: LocalizedError {
        case invalidURL
        case invalidResponse
        case server(status: Int, detail: String?)
        case decoding(Error)

        var errorDescription: String? {
            switch self {
            case .invalidURL: "Vestry 服务地址无效"
            case .invalidResponse: "Vestry 返回了无效响应"
            case let .server(status, detail): detail ?? "Vestry 同步失败（\(status)）"
            case let .decoding(error): "无法读取 Vestry 响应：\(error.localizedDescription)"
            }
        }
    }

    private struct ErrorEnvelope: Decodable {
        let detail: String?
        enum CodingKeys: String, CodingKey { case detail }
        private struct StructuredDetail: Decodable { let message: String?; let code: String? }
        init(from decoder: Decoder) throws {
            let values = try decoder.container(keyedBy: CodingKeys.self)
            if let message = try? values.decode(String.self, forKey: .detail) {
                detail = message
            } else if let structured = try? values.decode(StructuredDetail.self, forKey: .detail) {
                detail = structured.message ?? structured.code
            } else { detail = nil }
        }
    }
}

private final class DeviceTrustDelegate: NSObject, URLSessionTaskDelegate {
    let credentials: VestryCredentials
    init(credentials: VestryCredentials) { self.credentials = credentials }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse, newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        // A paired credential is never forwarded to a redirect target.
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask,
                    didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        guard let pin = credentials.certificateSHA256 else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        guard challenge.protectionSpace.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              challenge.protectionSpace.host.lowercased() == credentials.baseURL.host?.lowercased(),
              challenge.protectionSpace.port == (credentials.baseURL.port ?? 443),
              let trust = challenge.protectionSpace.serverTrust,
              let chain = SecTrustCopyCertificateChain(trust) as? [SecCertificate],
              let certificate = chain.first else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        let digest = SHA256.hash(data: SecCertificateCopyData(certificate) as Data)
            .map { String(format: "%02x", $0) }.joined()
        guard digest == pin else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        SecTrustSetPolicies(trust, SecPolicyCreateBasicX509())
        SecTrustSetAnchorCertificates(trust, [certificate] as CFArray)
        SecTrustSetAnchorCertificatesOnly(trust, true)
        guard SecTrustEvaluateWithError(trust, nil) else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}
