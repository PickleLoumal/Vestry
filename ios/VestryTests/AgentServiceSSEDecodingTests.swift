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
            "event: thinking",
            #"data: {"reasoning_tokens":3}"#,
            "event: text",
            #"data: {"text":"Runway is "}"#,
            "event: ref",
            #"data: {"fact_id":"fact_0001"}"#,
            "event: done",
            #"data: {"response_id":"resp_123","parts":[{"type":"text","text":"Runway is "},{"type":"ref","fact_id":"fact_0001"}],"facts":[\#(runwayFactJSON)],"sources":[],"approvals":[],"usage":{"input_tokens":10,"output_tokens":20,"reasoning_tokens":3},"duration_ms":1200,"formulas":{"runway_months":"\\\\frac{cash}{burn}"},"formula_fact_ids":{"runway_months":["fact_0001"]}}"#
        ])

        XCTAssertEqual(chunks.count, 3)

        guard case .log(let log) = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        XCTAssertEqual(log.agent, "orchestrator")
        XCTAssertEqual(log.message, "Reasoning (3 tokens)")

        guard case .textStream(let text) = chunks[1] else {
            return XCTFail("Expected text chunk")
        }
        XCTAssertEqual(text.text, "Runway is ")

        guard case .result(let result) = chunks[2] else {
            return XCTFail("Expected done chunk bridged to result")
        }
        XCTAssertEqual(result.markdown, "Runway is 7.5 months")
        XCTAssertEqual(result.facts.count, 1)
        XCTAssertEqual(result.facts.first?.id, "fact_0001")
        XCTAssertEqual(result.formulas["runway_months"], "\\frac{cash}{burn}")
    }

    func testStreamChunkDecoderIgnoresSSEControlFields() throws {
        let chunks = try decode(lines: [
            "event: thinking",
            "id: evt-1",
            "retry: 3000",
            #"data: {"reasoning_tokens":1}"#,
            "event: done",
            "id: evt-2",
            "retry: 1000",
            #"data: {"response_id":"resp_123","parts":[{"type":"text","text":"Done"}],"facts":[\#(runwayFactJSON)],"sources":[],"approvals":[],"usage":{"input_tokens":1,"output_tokens":1,"reasoning_tokens":0},"duration_ms":10,"formulas":{},"formula_fact_ids":{}}"#
        ])

        XCTAssertEqual(chunks.count, 2)

        guard case .log = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        guard case .result(let result) = chunks[1] else {
            return XCTFail("Expected done chunk bridged to result")
        }
        XCTAssertEqual(result.markdown, "Done")
    }

    func testStreamChunkDecoderIgnoresUnknownSSEEvents() throws {
        let chunks = try decode(lines: [
            "event: thinking",
            #"data: {"reasoning_tokens":1}"#,
            "event: rollout_hint",
            #"data: {"detail":"future phased event"}"#,
            "event: done",
            #"data: {"response_id":"resp_123","parts":[{"type":"text","text":"Done"}],"facts":[\#(runwayFactJSON)],"sources":[],"approvals":[],"usage":{"input_tokens":1,"output_tokens":1,"reasoning_tokens":0},"duration_ms":10,"formulas":{},"formula_fact_ids":{}}"#
        ])

        XCTAssertEqual(chunks.count, 2)

        guard case .log = chunks[0] else {
            return XCTFail("Expected log chunk")
        }
        guard case .result(let result) = chunks[1] else {
            return XCTFail("Expected done chunk bridged to result")
        }
        XCTAssertEqual(result.markdown, "Done")
    }

    func testDoneChunkCompatibilityTextFallsBackToStructuredParts() throws {
        let chunks = try decode(lines: [
            "event: done",
            #"data: {"response_id":"resp_123","parts":[{"type":"text","text":"Runway\n\nYour runway is "},{"type":"ref","fact_id":"fact_0001"},{"type":"text","text":" remaining."}],"facts":[\#(runwayFactJSON)],"sources":[],"approvals":[],"usage":{"input_tokens":1,"output_tokens":1,"reasoning_tokens":0},"duration_ms":10,"formulas":{},"formula_fact_ids":{}}"#
        ])

        XCTAssertEqual(chunks.count, 1)

        guard case .result(let result) = chunks[0] else {
            return XCTFail("Expected done chunk bridged to result")
        }
        XCTAssertEqual(result.markdown, "Runway\n\nYour runway is 7.5 months remaining.")
    }

    func testStreamChunkDecoderStillParsesLegacyNdjsonLine() throws {
        var decoder = StreamChunkDecoder(decoder: APIClient.vestryDecoder)

        let chunks = try decoder.consume(line: #"{"type":"result","markdown":"# Final","markdown_compat":"# Final","stream_version":"ndjson_v1"}"#)

        XCTAssertEqual(chunks.count, 1)

        guard case .result(let result) = chunks[0] else {
            return XCTFail("Expected legacy result chunk")
        }
        XCTAssertEqual(result.markdown, "# Final")
    }
}
