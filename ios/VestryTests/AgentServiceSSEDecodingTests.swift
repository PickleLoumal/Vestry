import XCTest
@testable import Vestry

final class AgentServiceSSEDecodingTests: XCTestCase {
    private let runwayFactJSON = #"{"id":"fact_0001","source":"quant","kind":"metric","label":"Runway","numeric_value":7.5,"display_value":"7.5 months","unit":"months","currency":null,"query_timestamp":"2026-03-23T00:00:00Z","tool_name":"quant_runway","api_endpoint":null,"field_path":null,"raw_fields":null,"url":null,"calculation_method":"cash / burn","confidence":1.0,"fact_scope":"user_financial","group":"runway","display_order":0}"#

    private func decode(lines: [String]) throws -> [StreamChunk] {
        var decoder = StreamChunkDecoder(decoder: APIClient.vestryDecoder)
        var chunks: [StreamChunk] = []

        for line in lines {
            chunks.append(contentsOf: try decoder.consume(line: line))
        }
        chunks.append(contentsOf: try decoder.finish())
        return chunks
    }

    func testStreamChunkDecoderParsesStructuredSSELinesWithoutBlankSeparators() throws {
        let chunks = try decode(lines: [
            "event: log",
            #"data: {"type":"log","agent":"strategist","action":"Synthesizing response","timestamp":1,"metadata":null,"elapsed_ms":12,"phase":"synthesis"}"#,
            "event: fact_upsert",
            #"data: {"fact":{"id":"fact_0001","source":"quant","kind":"metric","label":"Runway","numeric_value":7.5,"display_value":"7.5 months","unit":"months","currency":null,"query_timestamp":"2026-03-23T00:00:00Z","tool_name":"quant_runway","api_endpoint":null,"field_path":null,"raw_fields":null,"url":null,"calculation_method":"cash / burn","confidence":1.0,"fact_scope":"user_financial","group":"runway","display_order":0}}"#,
            "event: document_commit",
            #"data: {"document":{"blocks":[]},"facts":[\#(runwayFactJSON)],"formulas":{"runway_months":"\\\\frac{cash}{burn}"},"formula_fact_ids":{"runway_months":["fact_0001"]},"stream_version":"sse_v1","markdown_compat":"# Final"}"#
        ])

        XCTAssertEqual(chunks.count, 3)

        guard case .log(let log) = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        XCTAssertEqual(log.agent, "strategist")
        XCTAssertEqual(log.message, "Synthesizing response")

        guard case .factUpsert(let factUpsert) = chunks[1] else {
            return XCTFail("Expected fact_upsert chunk")
        }
        XCTAssertEqual(factUpsert.fact.id, "fact_0001")
        XCTAssertEqual(factUpsert.fact.displayValue, "7.5 months")

        guard case .documentCommit(let commit) = chunks[2] else {
            return XCTFail("Expected document_commit chunk")
        }
        XCTAssertEqual(commit.streamVersion, "sse_v1")
        XCTAssertEqual(commit.markdownCompat, "# Final")
        XCTAssertEqual(commit.facts.count, 1)
        XCTAssertEqual(commit.facts.first?.id, "fact_0001")
        XCTAssertEqual(commit.formulas["runway_months"], "\\frac{cash}{burn}")
    }

    func testStreamChunkDecoderIgnoresSSEControlFields() throws {
        let chunks = try decode(lines: [
            "event: log",
            "id: evt-1",
            "retry: 3000",
            #"data: {"type":"log","agent":"strategist","action":"Synthesizing response","timestamp":1,"metadata":null,"elapsed_ms":12,"phase":"synthesis"}"#,
            "event: fact_upsert",
            "id: evt-2",
            #"data: {"fact":{"id":"fact_0001","source":"quant","kind":"metric","label":"Runway","numeric_value":7.5,"display_value":"7.5 months","unit":"months","currency":null,"query_timestamp":"2026-03-23T00:00:00Z","tool_name":"quant_runway","api_endpoint":null,"field_path":null,"raw_fields":null,"url":null,"calculation_method":"cash / burn","confidence":1.0,"fact_scope":"user_financial","group":"runway","display_order":0}}"#,
            "event: document_commit",
            "retry: 1000",
            #"data: {"document":{"blocks":[]},"facts":[\#(runwayFactJSON)],"formulas":{},"formula_fact_ids":{},"stream_version":"sse_v1"}"#
        ])

        XCTAssertEqual(chunks.count, 3)

        guard case .log = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        guard case .factUpsert = chunks[1] else {
            return XCTFail("Expected fact_upsert chunk")
        }
        guard case .documentCommit = chunks[2] else {
            return XCTFail("Expected document_commit chunk")
        }
    }

    func testStreamChunkDecoderIgnoresUnknownSSEEvents() throws {
        let chunks = try decode(lines: [
            "event: log",
            #"data: {"type":"log","agent":"strategist","action":"Synthesizing response","timestamp":1,"metadata":null,"elapsed_ms":12,"phase":"synthesis"}"#,
            "event: rollout_hint",
            #"data: {"detail":"future phased event"}"#,
            "event: document_commit",
            #"data: {"document":{"blocks":[]},"facts":[\#(runwayFactJSON)],"formulas":{},"formula_fact_ids":{},"stream_version":"sse_v1"}"#
        ])

        XCTAssertEqual(chunks.count, 2)

        guard case .log = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        guard case .documentCommit = chunks[1] else {
            return XCTFail("Expected document_commit chunk")
        }
    }

    func testDocumentCommitCompatibilityTextFallsBackToStructuredDocument() throws {
        let chunks = try decode(lines: [
            "event: document_commit",
            #"data: {"document":{"blocks":[{"id":"block_0001","type":"heading","parts":[{"kind":"text","text":"Runway"}]},{"id":"block_0002","type":"paragraph","parts":[{"kind":"text","text":"Your runway is "},{"kind":"fact","fact_id":"fact_0001"},{"kind":"text","text":" remaining."}]}]},"facts":[\#(runwayFactJSON)],"formulas":{},"formula_fact_ids":{},"stream_version":"sse_v1"}"#
        ])

        XCTAssertEqual(chunks.count, 1)

        guard case .documentCommit(let commit) = chunks[0] else {
            return XCTFail("Expected document_commit chunk")
        }

        XCTAssertNil(commit.markdownCompat)
        XCTAssertEqual(commit.compatibilityText, "Runway\n\nYour runway is 7.5 months remaining.")
    }

    func testStreamChunkDecoderStillParsesLegacyNdjsonLine() throws {
        var decoder = StreamChunkDecoder(decoder: APIClient.vestryDecoder)

        let chunks = try decoder.consume(line: #"{"type":"result","markdown":"# Final","markdown_compat":"# Final","stream_version":"ndjson_v1"}"#)

        XCTAssertEqual(chunks.count, 1)

        guard case .result(let result) = chunks[0] else {
            return XCTFail("Expected legacy result chunk")
        }
        XCTAssertEqual(result.markdown, "# Final")
        XCTAssertEqual(result.markdownCompat, "# Final")
        XCTAssertEqual(result.streamVersion, "ndjson_v1")
    }
}
