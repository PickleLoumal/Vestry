import Foundation

actor AgentService {
    static let shared = AgentService()
    
    private init() {}
    
    struct AnalyzeRequest: Encodable {
        let query: String
    }
    
    func streamAnalysis(
        query: String,
        ledgerId _: String
    ) async throws -> AsyncThrowingStream<StreamChunk, Error> {
        let request = AnalyzeRequest(query: query)
        let bytes = try await APIClient.shared.stream(
            endpoint: "/agents/analyze/sse",
            body: request
        )
        
        return AsyncThrowingStream { continuation in
            Task {
                var decoder = StreamChunkDecoder(decoder: APIClient.vestryDecoder)

                do {
                    for try await line in bytes.lines {
                        for chunk in try decoder.consume(line: line) {
                            continuation.yield(chunk)
                        }
                    }

                    for chunk in try decoder.finish() {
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
