import Foundation

enum JSONValue: Decodable, Equatable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
        } else if let value = try? container.decode(Bool.self) {
            self = .bool(value)
        } else if let value = try? container.decode(Double.self) {
            self = .number(value)
        } else if let value = try? container.decode(String.self) {
            self = .string(value)
        } else if let value = try? container.decode([String: JSONValue].self) {
            self = .object(value)
        } else if let value = try? container.decode([JSONValue].self) {
            self = .array(value)
        } else {
            throw DecodingError.dataCorruptedError(
                in: container,
                debugDescription: "Unsupported JSON value"
            )
        }
    }
}

enum FactSource: String, Decodable, Equatable {
    case quant
    case calc
    case scout
}

enum FactKind: String, Decodable, Equatable {
    case metric
    case price
    case ratio
    case cashflow
    case simulation
    case derived
}

enum FactScope: String, Decodable, Equatable {
    case userFinancial = "user_financial"
    case externalMarket = "external_market"
    case derived
}

struct FactRow: Decodable, Equatable {
    let id: String
    let source: FactSource
    let kind: FactKind
    let label: String
    let numericValue: Double?
    let displayValue: String
    let unit: String?
    let currency: String?
    let queryTimestamp: String
    let toolName: String?
    let apiEndpoint: String?
    let fieldPath: String?
    let rawFields: [String]?
    let url: String?
    let calculationMethod: String?
    let confidence: Double?
    let factScope: FactScope
    let group: String?
    let displayOrder: Int?
}

struct LogChunk: Decodable, Equatable {
    let agent: String
    let action: String
    let timestamp: Double?
    let metadata: [String: JSONValue]?
    let elapsedMs: Int?
    let phase: String?

    var message: String { action }

    private enum CodingKeys: String, CodingKey {
        case agent
        case action
        case message
        case timestamp
        case metadata
        case elapsedMs
        case phase
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        agent = try container.decodeIfPresent(String.self, forKey: .agent) ?? "system"
        action = try container.decodeIfPresent(String.self, forKey: .action)
            ?? container.decode(String.self, forKey: .message)
        timestamp = try container.decodeIfPresent(Double.self, forKey: .timestamp)
        metadata = try container.decodeIfPresent([String: JSONValue].self, forKey: .metadata)
        elapsedMs = try container.decodeIfPresent(Int.self, forKey: .elapsedMs)
        phase = try container.decodeIfPresent(String.self, forKey: .phase)
    }

    init(
        agent: String,
        action: String,
        timestamp: Double? = nil,
        metadata: [String: JSONValue]? = nil,
        elapsedMs: Int? = nil,
        phase: String? = nil
    ) {
        self.agent = agent
        self.action = action
        self.timestamp = timestamp
        self.metadata = metadata
        self.elapsedMs = elapsedMs
        self.phase = phase
    }
}

struct ProgressChunk: Decodable, Equatable {
    let agent: String
    let step: Int
    let totalSteps: Int
    let message: String

    var progress: Double { Double(step) }
    var total: Double { Double(totalSteps) }

    private enum CodingKeys: String, CodingKey {
        case agent
        case step
        case totalSteps
        case progress
        case total
        case message
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        agent = try container.decodeIfPresent(String.self, forKey: .agent) ?? "system"
        if let step = try container.decodeIfPresent(Int.self, forKey: .step),
           let totalSteps = try container.decodeIfPresent(Int.self, forKey: .totalSteps) {
            self.step = step
            self.totalSteps = totalSteps
        } else {
            let legacyProgress = try container.decodeIfPresent(Double.self, forKey: .progress) ?? 0
            let legacyTotal = try container.decodeIfPresent(Double.self, forKey: .total) ?? 0
            self.step = Int(legacyProgress)
            self.totalSteps = Int(legacyTotal)
        }
        message = try container.decodeIfPresent(String.self, forKey: .message) ?? ""
    }
}

struct TextStreamChunk: Decodable, Equatable {
    let content: String

    var text: String { content }

    private enum CodingKeys: String, CodingKey {
        case content
        case text
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        content = try container.decodeIfPresent(String.self, forKey: .content)
            ?? container.decode(String.self, forKey: .text)
    }

    init(content: String) {
        self.content = content
    }
}

struct ResultChunk: Decodable, Equatable {
    let markdown: String
    let formulas: [String: String]
    let formulaFactIds: [String: [String]]
    let facts: [FactRow]

    private enum CodingKeys: String, CodingKey {
        case markdown
        case formulas
        case formulaFactIds
        case facts
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        markdown = try container.decode(String.self, forKey: .markdown)
        formulas = try container.decodeIfPresent([String: String].self, forKey: .formulas) ?? [:]
        formulaFactIds = try container.decodeIfPresent([String: [String]].self, forKey: .formulaFactIds) ?? [:]
        facts = try container.decodeIfPresent([FactRow].self, forKey: .facts) ?? []
    }

    init(
        markdown: String,
        formulas: [String: String] = [:],
        formulaFactIds: [String: [String]] = [:],
        facts: [FactRow] = []
    ) {
        self.markdown = markdown
        self.formulas = formulas
        self.formulaFactIds = formulaFactIds
        self.facts = facts
    }
}

struct ErrorChunk: Decodable, Equatable {
    let detail: String
    let code: String?
    let recoverable: Bool

    var error: String { detail }
    var details: String? { code }

    private enum CodingKeys: String, CodingKey {
        case detail
        case error
        case code
        case recoverable
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        detail = try container.decodeIfPresent(String.self, forKey: .detail)
            ?? container.decode(String.self, forKey: .error)
        code = try container.decodeIfPresent(String.self, forKey: .code)
        recoverable = try container.decodeIfPresent(Bool.self, forKey: .recoverable) ?? true
    }
}

private enum AnalysisPartType: String, Decodable {
    case text
    case ref
}

private struct AnalysisPartPayload: Decodable {
    let type: AnalysisPartType
    let text: String?
    let factId: String?
}

private struct SseThinkingPayload: Decodable {
    let reasoningTokens: Int?
}

private struct SseToolStartPayload: Decodable {
    let toolName: String
}

private struct SseToolEndPayload: Decodable {
    let toolName: String
}

private struct SseSourcePayload: Decodable {
    let url: String
    let title: String?
}

private struct SseApprovalPayload: Decodable {
    let summary: String
}

private struct SseDonePayload: Decodable {
    let parts: [AnalysisPartPayload]
    let facts: [FactRow]
    let formulas: [String: String]
    let formulaFactIds: [String: [String]]

    private enum CodingKeys: String, CodingKey {
        case parts
        case facts
        case formulas
        case formulaFactIds
    }

    func resultChunk() -> ResultChunk {
        ResultChunk(
            markdown: renderParts(parts: parts, facts: facts),
            formulas: formulas,
            formulaFactIds: formulaFactIds,
            facts: facts
        )
    }

    private func renderParts(parts: [AnalysisPartPayload], facts: [FactRow]) -> String {
        let factsById = Dictionary(uniqueKeysWithValues: facts.map { ($0.id, $0.displayValue) })
        let rendered = parts.map { part -> String in
            switch part.type {
            case .text:
                return part.text ?? ""
            case .ref:
                guard let factId = part.factId else {
                    return ""
                }
                return factsById[factId] ?? "[\(factId)]"
            }
        }
        .joined()
        .trimmingCharacters(in: .whitespacesAndNewlines)

        return rendered.isEmpty ? "Analysis complete." : rendered
    }
}

enum StreamChunkDecodingError: Error, LocalizedError, Equatable {
    case unsupportedLegacyType(String)
    case unsupportedSSEEvent(String)

    var errorDescription: String? {
        switch self {
        case .unsupportedLegacyType(let type):
            return "Unsupported legacy stream chunk type: \(type)"
        case .unsupportedSSEEvent(let event):
            return "Unsupported SSE event: \(event)"
        }
    }
}

enum StreamChunk: Equatable {
    case log(LogChunk)
    case progress(ProgressChunk)
    case textStream(TextStreamChunk)
    case result(ResultChunk)
    case error(ErrorChunk)

    private struct LegacyTypeEnvelope: Decodable {
        let type: String
    }

    static func decodeLegacyLine(_ data: Data, decoder: JSONDecoder) throws -> StreamChunk {
        let envelope = try decoder.decode(LegacyTypeEnvelope.self, from: data)

        switch envelope.type {
        case "log":
            return .log(try decoder.decode(LogChunk.self, from: data))
        case "progress":
            return .progress(try decoder.decode(ProgressChunk.self, from: data))
        case "text_stream":
            return .textStream(try decoder.decode(TextStreamChunk.self, from: data))
        case "result":
            return .result(try decoder.decode(ResultChunk.self, from: data))
        case "error":
            return .error(try decoder.decode(ErrorChunk.self, from: data))
        default:
            throw StreamChunkDecodingError.unsupportedLegacyType(envelope.type)
        }
    }

    static func decodeSSEFrame(
        event: String,
        data: Data,
        decoder: JSONDecoder
    ) throws -> StreamChunk {
        switch event {
        case "thinking":
            let payload = try decoder.decode(SseThinkingPayload.self, from: data)
            let tokens = payload.reasoningTokens ?? 0
            return .log(LogChunk(agent: "orchestrator", action: "Reasoning (\(tokens) tokens)"))
        case "tool_start":
            let payload = try decoder.decode(SseToolStartPayload.self, from: data)
            return .log(LogChunk(agent: "orchestrator", action: "Calling \(payload.toolName)"))
        case "tool_end":
            let payload = try decoder.decode(SseToolEndPayload.self, from: data)
            return .log(LogChunk(agent: "orchestrator", action: "Completed \(payload.toolName)"))
        case "text":
            return .textStream(try decoder.decode(TextStreamChunk.self, from: data))
        case "source":
            let payload = try decoder.decode(SseSourcePayload.self, from: data)
            return .log(LogChunk(agent: "scout", action: "Found source: \(payload.title ?? payload.url)"))
        case "approval":
            let payload = try decoder.decode(SseApprovalPayload.self, from: data)
            return .log(LogChunk(agent: "orchestrator", action: "Approval required: \(payload.summary)"))
        case "done":
            return .result(try decoder.decode(SseDonePayload.self, from: data).resultChunk())
        case "error":
            return .error(try decoder.decode(ErrorChunk.self, from: data))
        default:
            throw StreamChunkDecodingError.unsupportedSSEEvent(event)
        }
    }
}

struct StreamChunkDecoder {
    private let decoder: JSONDecoder
    private var currentEvent = "message"
    private var dataLines: [String] = []

    init(decoder: JSONDecoder) {
        self.decoder = decoder
    }

    mutating func consume(line: String) throws -> [StreamChunk] {
        let trimmed = line.trimmingCharacters(in: .whitespacesAndNewlines)

        if trimmed.isEmpty {
            return try flushPendingFrame()
        }

        if trimmed.hasPrefix(":") {
            return []
        }

        if line.hasPrefix("event:") {
            var emitted: [StreamChunk] = []
            if !dataLines.isEmpty {
                emitted = try flushPendingFrame()
            }
            currentEvent = String(line.dropFirst("event:".count)).trimmingCharacters(in: .whitespaces)
            return emitted
        }

        if line.hasPrefix("data:") {
            let rawValue = String(line.dropFirst("data:".count))
            dataLines.append(rawValue.hasPrefix(" ") ? String(rawValue.dropFirst()) : rawValue)
            return []
        }

        if line.hasPrefix("id:") || line.hasPrefix("retry:") {
            return []
        }

        var emitted: [StreamChunk] = []
        if !dataLines.isEmpty {
            emitted = try flushPendingFrame()
        }
        emitted.append(try StreamChunk.decodeLegacyLine(Data(line.utf8), decoder: decoder))
        return emitted
    }

    mutating func finish() throws -> [StreamChunk] {
        try flushPendingFrame()
    }

    private mutating func flushPendingFrame() throws -> [StreamChunk] {
        guard !dataLines.isEmpty else {
            currentEvent = "message"
            return []
        }

        let payload = dataLines.joined(separator: "\n")
        let event = currentEvent

        dataLines.removeAll()
        currentEvent = "message"

        do {
            return [
                try StreamChunk.decodeSSEFrame(
                    event: event,
                    data: Data(payload.utf8),
                    decoder: decoder
                )
            ]
        } catch StreamChunkDecodingError.unsupportedSSEEvent {
            return []
        }
    }
}
