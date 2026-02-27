import Foundation

struct LogChunk: Decodable {
    let message: String
}

struct ProgressChunk: Decodable {
    let progress: Double
    let total: Double
}

struct TextStreamChunk: Decodable {
    let text: String
}

struct ResultChunk: Decodable {
    let markdown: String
    let citations: [String]?
}

struct ErrorChunk: Decodable {
    let error: String
    let details: String?
}

enum StreamChunk: Decodable {
    case log(LogChunk)
    case progress(ProgressChunk)
    case textStream(TextStreamChunk)
    case result(ResultChunk)
    case error(ErrorChunk)
    
    private enum CodingKeys: String, CodingKey {
        case type
        case data
    }
    
    init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        let type = try container.decode(String.self, forKey: .type)
        
        switch type {
        case "log":
            let data = try container.decode(LogChunk.self, forKey: .data)
            self = .log(data)
        case "progress":
            let data = try container.decode(ProgressChunk.self, forKey: .data)
            self = .progress(data)
        case "text_stream":
            let data = try container.decode(TextStreamChunk.self, forKey: .data)
            self = .textStream(data)
        case "result":
            let data = try container.decode(ResultChunk.self, forKey: .data)
            self = .result(data)
        case "error":
            let data = try container.decode(ErrorChunk.self, forKey: .data)
            self = .error(data)
        default:
            throw DecodingError.dataCorruptedError(forKey: .type, in: container, debugDescription: "Unknown chunk type: \(type)")
        }
    }
}
