import Foundation

actor AgentService {
    static let shared = AgentService()
    
    private init() {}
    
    struct AnalyzeRequest: Encodable {
        let query: String
        let ledgerId: String
    }
    
    func streamAnalysis(query: String, ledgerId: String) async throws -> AsyncThrowingStream<StreamChunk, Error> {
        let request = AnalyzeRequest(query: query, ledgerId: ledgerId)
        let bytes = try await APIClient.shared.stream(endpoint: "/agents/analyze/stream", body: request)
        
        return AsyncThrowingStream { continuation in
            Task {
                do {
                    for try await line in bytes.lines {
                        guard let data = line.data(using: .utf8) else { continue }
                        let chunk = try APIClient.vestryDecoder.decode(StreamChunk.self, from: data)
                        continuation.yield(chunk)
                    }
                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
        }
    }
}
