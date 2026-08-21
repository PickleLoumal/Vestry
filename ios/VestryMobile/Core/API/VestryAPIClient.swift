import Foundation

actor VestryAPIClient {
    static let shared = VestryAPIClient()

    private let session: URLSession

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
        return try await perform(request)
    }

    func send<Response: Decodable & Sendable>(
        _ path: String,
        method: String,
        credentials: VestryCredentials
    ) async throws -> Response {
        try await perform(request(path, method: method, credentials: credentials))
    }

    private func request(
        _ path: String,
        method: String,
        credentials: VestryCredentials
    ) throws -> URLRequest {
        let normalizedPath = path.hasPrefix("/") ? String(path.dropFirst()) : path
        let url = credentials.baseURL.appending(path: normalizedPath)
        guard url.scheme != nil else { throw APIError.invalidURL }
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.timeoutInterval = 30
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.setValue("Bearer \(credentials.accessToken)", forHTTPHeaderField: "Authorization")
        request.setValue("1", forHTTPHeaderField: "X-Vestry-User")
        return request
    }

    private func perform<Response: Decodable>(_ request: URLRequest) async throws -> Response {
        let (data, response) = try await session.data(for: request)
        guard let http = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        guard (200 ..< 300).contains(http.statusCode) else {
            let detail = (try? JSONDecoder().decode(ErrorEnvelope.self, from: data).detail)
            throw APIError.server(status: http.statusCode, detail: detail)
        }
        do {
            return try JSONDecoder().decode(Response.self, from: data)
        } catch {
            throw APIError.decoding(error)
        }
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
    }
}
