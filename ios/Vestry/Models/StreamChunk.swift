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

extension JSONValue {
    var stringValue: String? {
        guard case .string(let value) = self else {
            return nil
        }
        return value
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

enum NarrativeBlockType: String, Decodable, Equatable {
    case paragraph
    case heading
    case bulletItem = "bullet_item"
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

struct NarrativeBlock: Decodable, Equatable {
    let id: String
    let type: NarrativeBlockType
    let parts: [[String: JSONValue]]

    private enum CodingKeys: String, CodingKey {
        case id
        case type
        case parts
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        id = try container.decode(String.self, forKey: .id)
        type = try container.decode(NarrativeBlockType.self, forKey: .type)
        parts = try container.decodeIfPresent([[String: JSONValue]].self, forKey: .parts) ?? []
    }
}

struct NarrativeDocument: Decodable, Equatable {
    let blocks: [NarrativeBlock]

    private enum CodingKeys: String, CodingKey {
        case blocks
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        blocks = try container.decodeIfPresent([NarrativeBlock].self, forKey: .blocks) ?? []
    }

    init(blocks: [NarrativeBlock]) {
        self.blocks = blocks
    }

    func compatibilityText(facts: [FactRow] = []) -> String {
        let factsById = Dictionary(uniqueKeysWithValues: facts.map { ($0.id, $0.displayValue) })

        return blocks.compactMap { block in
            let text = block.parts.map { part -> String in
                if let text = part["text"]?.stringValue {
                    return text
                }

                if let factId = part["fact_id"]?.stringValue ?? part["factId"]?.stringValue {
                    return factsById[factId] ?? ""
                }

                if let displayValue = part["display_value"]?.stringValue ?? part["displayValue"]?.stringValue {
                    return displayValue
                }

                if let label = part["label"]?.stringValue {
                    return label
                }

                return ""
            }
            .joined()
            .trimmingCharacters(in: .whitespacesAndNewlines)

            guard !text.isEmpty else {
                return nil
            }

            switch block.type {
            case .bulletItem:
                return "- \(text)"
            case .heading, .paragraph:
                return text
            }
        }
        .joined(separator: "\n\n")
    }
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
    let markdownCompat: String?
    let sourceUrls: [String]
    let formulas: [String: String]
    let formulaFactIds: [String: [String]]
    let facts: [FactRow]
    let document: NarrativeDocument?
    let streamVersion: String?

    private enum CodingKeys: String, CodingKey {
        case markdown
        case markdownCompat
        case sourceUrls
        case formulas
        case formulaFactIds
        case facts
        case document
        case streamVersion
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        markdown = try container.decode(String.self, forKey: .markdown)
        markdownCompat = try container.decodeIfPresent(String.self, forKey: .markdownCompat)
        sourceUrls = try container.decodeIfPresent([String].self, forKey: .sourceUrls) ?? []
        formulas = try container.decodeIfPresent([String: String].self, forKey: .formulas) ?? [:]
        formulaFactIds = try container.decodeIfPresent([String: [String]].self, forKey: .formulaFactIds) ?? [:]
        facts = try container.decodeIfPresent([FactRow].self, forKey: .facts) ?? []
        document = try container.decodeIfPresent(NarrativeDocument.self, forKey: .document)
        streamVersion = try container.decodeIfPresent(String.self, forKey: .streamVersion)
    }

    init(
        markdown: String,
        markdownCompat: String?,
        sourceUrls: [String],
        formulas: [String: String],
        formulaFactIds: [String: [String]],
        facts: [FactRow],
        document: NarrativeDocument?,
        streamVersion: String?
    ) {
        self.markdown = markdown
        self.markdownCompat = markdownCompat
        self.sourceUrls = sourceUrls
        self.formulas = formulas
        self.formulaFactIds = formulaFactIds
        self.facts = facts
        self.document = document
        self.streamVersion = streamVersion
    }
}

struct FactUpsertChunk: Decodable, Equatable {
    let fact: FactRow
}

struct NarrativeOpenChunk: Decodable, Equatable {
    let blockId: String
    let blockType: NarrativeBlockType
}

struct NarrativeTextChunk: Decodable, Equatable {
    let blockId: String
    let text: String
}

struct NarrativeFactChunk: Decodable, Equatable {
    let blockId: String
    let factId: String
}

struct NarrativeCloseChunk: Decodable, Equatable {
    let blockId: String
}

struct DocumentCommitChunk: Decodable, Equatable {
    let document: NarrativeDocument
    let facts: [FactRow]
    let formulas: [String: String]
    let formulaFactIds: [String: [String]]
    let streamVersion: String
    let markdownCompat: String?

    private enum CodingKeys: String, CodingKey {
        case document
        case facts
        case formulas
        case formulaFactIds
        case streamVersion
        case markdownCompat
    }

    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        document = try container.decodeIfPresent(NarrativeDocument.self, forKey: .document)
            ?? NarrativeDocument(blocks: [])
        facts = try container.decodeIfPresent([FactRow].self, forKey: .facts) ?? []
        formulas = try container.decodeIfPresent([String: String].self, forKey: .formulas) ?? [:]
        formulaFactIds = try container.decodeIfPresent([String: [String]].self, forKey: .formulaFactIds) ?? [:]
        streamVersion = try container.decode(String.self, forKey: .streamVersion)
        markdownCompat = try container.decodeIfPresent(String.self, forKey: .markdownCompat)
    }

    init(
        document: NarrativeDocument,
        facts: [FactRow],
        formulas: [String: String],
        formulaFactIds: [String: [String]],
        streamVersion: String,
        markdownCompat: String?
    ) {
        self.document = document
        self.facts = facts
        self.formulas = formulas
        self.formulaFactIds = formulaFactIds
        self.streamVersion = streamVersion
        self.markdownCompat = markdownCompat
    }

    var compatibilityText: String {
        if let markdownCompat,
           !markdownCompat.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            return markdownCompat
        }

        return document.compatibilityText(facts: facts)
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
    case factUpsert(FactUpsertChunk)
    case narrativeOpen(NarrativeOpenChunk)
    case narrativeText(NarrativeTextChunk)
    case narrativeFact(NarrativeFactChunk)
    case narrativeClose(NarrativeCloseChunk)
    case documentCommit(DocumentCommitChunk)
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
        case "log":
            return .log(try decoder.decode(LogChunk.self, from: data))
        case "fact_upsert":
            return .factUpsert(try decoder.decode(FactUpsertChunk.self, from: data))
        case "narrative_open":
            return .narrativeOpen(try decoder.decode(NarrativeOpenChunk.self, from: data))
        case "narrative_text":
            return .narrativeText(try decoder.decode(NarrativeTextChunk.self, from: data))
        case "narrative_fact":
            return .narrativeFact(try decoder.decode(NarrativeFactChunk.self, from: data))
        case "narrative_close":
            return .narrativeClose(try decoder.decode(NarrativeCloseChunk.self, from: data))
        case "document_commit":
            return .documentCommit(try decoder.decode(DocumentCommitChunk.self, from: data))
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
