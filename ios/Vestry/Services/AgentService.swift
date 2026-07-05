import Foundation

actor AgentService {
    static let shared = AgentService()
    
    private init() {}
    
    enum AgentServiceError: Error, LocalizedError {
        case websocketRuntimeRequired

        var errorDescription: String? {
            switch self {
            case .websocketRuntimeRequired:
                return "iOS chat streaming requires the WebSocket chat runtime and is currently disabled."
            }
        }
    }
    
    func streamAnalysis(
        query _: String,
        ledgerId _: String
    ) async throws -> AsyncThrowingStream<StreamChunk, Error> {
        throw AgentServiceError.websocketRuntimeRequired
    }
}
