import Foundation

actor AgentService {
    static let shared = AgentService()
    
    private init() {}
    
    struct AnalyzeRequest: Encodable {
        let query: String
    }

    private func streamEndpoint(useLegacyEndpoint: Bool) -> String {
        useLegacyEndpoint ? "/agents/analyze/stream" : "/agents/analyze/sse"
    }

    private static func compatibilityChunks(for chunk: StreamChunk) -> [StreamChunk] {
        switch chunk {
        case .narrativeText(let narrativeText):
            return [
                chunk,
                .textStream(TextStreamChunk(content: narrativeText.text))
            ]
        case .documentCommit(let commit):
            let compatibilityText = commit.compatibilityText
            return [
                chunk,
                .result(
                    ResultChunk(
                        markdown: compatibilityText,
                        markdownCompat: compatibilityText.isEmpty ? nil : compatibilityText,
                        sourceUrls: [],
                        formulas: commit.formulas,
                        formulaFactIds: commit.formulaFactIds,
                        facts: commit.facts,
                        document: commit.document,
                        streamVersion: commit.streamVersion
                    )
                )
            ]
        default:
            return [chunk]
        }
    }
    
    func streamAnalysis(
        query: String,
        ledgerId _: String,
        useLegacyEndpoint: Bool = false
    ) async throws -> AsyncThrowingStream<StreamChunk, Error> {
        let request = AnalyzeRequest(query: query)
        let bytes = try await APIClient.shared.stream(
            endpoint: streamEndpoint(useLegacyEndpoint: useLegacyEndpoint),
            body: request
        )
        
        return AsyncThrowingStream { continuation in
            Task {
                var decoder = StreamChunkDecoder(decoder: APIClient.vestryDecoder)

                do {
                    for try await line in bytes.lines {
                        for chunk in try decoder.consume(line: line) {
                            for bridgedChunk in Self.compatibilityChunks(for: chunk) {
                                continuation.yield(bridgedChunk)
                            }
                        }
                    }

                    for chunk in try decoder.finish() {
                        for bridgedChunk in Self.compatibilityChunks(for: chunk) {
                            continuation.yield(bridgedChunk)
                        }
                    }

                    continuation.finish()
                } catch {
                    continuation.finish(throwing: error)
                }
            }
        }
    }
}
