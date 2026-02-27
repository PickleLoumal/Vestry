import Foundation

actor APIClient {
    static let shared = APIClient()
    
    private let session: URLSession
    
    private init() {
        let configuration = URLSessionConfiguration.default
        configuration.timeoutIntervalForRequest = 30
        self.session = URLSession(configuration: configuration)
    }
    
    static var vestryDecoder: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }
    
    static var vestryEncoder: JSONEncoder {
        let encoder = JSONEncoder()
        encoder.keyEncodingStrategy = .convertToSnakeCase
        return encoder
    }
    
    private func getBaseURL() throws -> String {
        if let url = try? KeychainService.shared.getBaseURL(), !url.isEmpty {
            return url
        }
        return "http://127.0.0.1:8000"
    }
    
    private func getToken() throws -> String? {
        return try? KeychainService.shared.getToken()
    }
    
    private func buildRequest(endpoint: String, method: String, body: Data? = nil) throws -> URLRequest {
        let baseURLString = try getBaseURL()
        let trimmedEndpoint = endpoint.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        guard let url = URL(string: "\(baseURLString)/\(trimmedEndpoint)") else {
            throw APIError.invalidURL
        }
        
        var request = URLRequest(url: url)
        request.httpMethod = method
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        
        if let token = try getToken() {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        
        if let body = body {
            request.httpBody = body
        }
        
        return request
    }
    
    func request<T: Decodable>(endpoint: String, method: String = "GET", body: Encodable? = nil) async throws -> T {
        var bodyData: Data? = nil
        if let body = body {
            bodyData = try Self.vestryEncoder.encode(body)
        }
        
        let req = try buildRequest(endpoint: endpoint, method: method, body: bodyData)
        
        let (data, response) = try await session.data(for: req)
        
        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        
        guard (200...299).contains(httpResponse.statusCode) else {
            if httpResponse.statusCode == 401 || httpResponse.statusCode == 403 {
                throw APIError.unauthorized
            }
            throw APIError.serverError(statusCode: httpResponse.statusCode, data: data)
        }
        
        do {
            return try Self.vestryDecoder.decode(T.self, from: data)
        } catch {
            throw APIError.decodingError(error)
        }
    }
    
    func requestNoContent(endpoint: String, method: String = "GET", body: Encodable? = nil) async throws {
        var bodyData: Data? = nil
        if let body = body {
            bodyData = try Self.vestryEncoder.encode(body)
        }
        
        let req = try buildRequest(endpoint: endpoint, method: method, body: bodyData)
        
        let (data, response) = try await session.data(for: req)
        
        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        
        guard (200...299).contains(httpResponse.statusCode) else {
            if httpResponse.statusCode == 401 || httpResponse.statusCode == 403 {
                throw APIError.unauthorized
            }
            throw APIError.serverError(statusCode: httpResponse.statusCode, data: data)
        }
    }
    
    func stream(endpoint: String, body: Encodable?) async throws -> URLSession.AsyncBytes {
        var bodyData: Data? = nil
        if let body = body {
            bodyData = try Self.vestryEncoder.encode(body)
        }
        
        let req = try buildRequest(endpoint: endpoint, method: "POST", body: bodyData)
        let (bytes, response) = try await session.bytes(for: req)
        
        guard let httpResponse = response as? HTTPURLResponse else {
            throw APIError.invalidResponse
        }
        
        guard (200...299).contains(httpResponse.statusCode) else {
            throw APIError.serverError(statusCode: httpResponse.statusCode, data: nil)
        }
        
        return bytes
    }
}
