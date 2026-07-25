import Foundation
import XCTest

@testable import Vestry

final class AgentServiceSSEDecodingTests: XCTestCase {
  private let hashA = String(repeating: "a", count: 64)
  private let hashB = String(repeating: "b", count: 64)
  private let hashC = String(repeating: "c", count: 64)
  private let hashD = String(repeating: "d", count: 64)
  private let runwayQuoteHash = "13ab959ab296783b96eb3804f2a78c338a96afb0596b3904a0729ad24bac6634"

  private func answerEventJSON(
    runId: String = "run_123",
    graphRunId: String = "run_123",
    documentSchemaVersion: Int = 1
  ) -> String {
    #"{"event":"answer_document","run_id":"\#(runId)","sequence":4,"node":"finalize","document":{"schema_version":\#(documentSchemaVersion),"document_id":"doc_123","revision":1,"visibility":"user","blocks":[{"type":"paragraph","block_id":"block_1","inlines":[{"type":"text","node_id":"node_1","text":"Runway is ","marks":[]},{"type":"evidence_value","node_id":"node_2","mention_id":"mention_value","evidence_id":"evidence_runway","claim_id":"claim_1","edge_id":"edge_1","marks":["strong"]},{"type":"citation","node_id":"node_3","mention_id":"mention_citation","evidence_ids":["evidence_runway"],"claim_id":"claim_1","edge_id":"edge_1"}]}],"plain_text":"Runway is 7.5 months","digest":"\#(hashA)"},"attribution":{"schema_version":1,"graph_id":"graph_123","run_id":"\#(graphRunId)","session_id":"session_123","document_id":"doc_123","revision":1,"sources":[{"source_id":"source_1","source_kind":"quant","title":"Runway calculation","source_revision":"revision_1","captured_at":"2026-07-20T00:00:00Z","uri":null,"content_hash":"\#(hashB)","metadata":{}}],"evidence":[{"evidence_id":"evidence_runway","origin_run_id":"\#(graphRunId)","origin_call_id":"call_1","tool_name":"quant_runway","source":"quant","kind":"fact","label":"Runway","display_value":"7.5 months","quantity":{"decimal_value":"7.5","dimension":"duration","canonical_unit":"month","currency":null,"per_unit":null,"measure":"runway","entity_scope":"ledger_1","temporal_scope":"as_of_2026-07-20","aggregation":null,"scenario_id":null},"source_revision":"revision_1","locator":"$.runway_months","captured_at":"2026-07-20T00:00:00Z","confidence":1.0,"fingerprint":"\#(hashC)","source_span_ids":["span_source_1"],"metadata":{}}],"evidence_spans":[{"kind":"structured","span_id":"span_source_1","source_id":"source_1","source_revision":"revision_1","locator":"$.runway_months","record_key":null,"value_hash":"\#(hashD)"}],"claims":[{"claim_id":"claim_1","ordinal":0,"claim_text":"7.5 months","answer_span_id":"answer_span_1","claim_type":"numeric","verifiability":"verifiable","entity_scope":"ledger_1","temporal_scope":"as_of_2026-07-20","polarity":"positive"}],"answer_spans":[{"span_id":"answer_span_1","claim_id":"claim_1","start":{"block_id":"block_1","leaf_id":"node_2","utf8_offset":0,"affinity":"before"},"end":{"block_id":"block_1","leaf_id":"node_2","utf8_offset":10,"affinity":"after"},"quote":"7.5 months","quote_hash":"\#(runwayQuoteHash)"}],"edges":[{"edge_id":"edge_1","claim_id":"claim_1","relation":"supports","support_mode":"direct","bindings":[{"evidence_id":"evidence_runway","mention_ids":["mention_value","mention_citation"],"evidence_span_ids":["span_source_1"],"role":"premise","necessity":"necessary"}],"formula_id":null,"confidence":1.0,"evaluator":"deterministic","explanation":null}],"assessments":[{"assessment_id":"assessment_1","claim_id":"claim_1","status":"verified_direct","edge_ids":["edge_1"],"confidence":1.0,"reason_codes":[],"authoritative":true}],"formulas":[],"issues":[],"metrics":[{"name":"citation_recall","numerator":1,"denominator":1,"value":"1"}],"graph_hash":"\#(hashB)"}}"#
  }

  private func decode(lines: [String]) throws -> [StreamChunk] {
    var decoder = StreamChunkDecoder(decoder: attributedAnswerDecoder())
    var chunks: [StreamChunk] = []

    for line in lines {
      chunks.append(contentsOf: try decoder.consume(line: line))
    }
    chunks.append(contentsOf: try decoder.finish())
    return chunks
  }

  func testDecoderPublishesTypedAnswerDocumentAtomically() throws {
    let chunks = try decode(lines: [
      "event: assistant_message_delta",
      #"data: {"event":"assistant_message_delta","run_id":"run_123","sequence":3,"node":"synthesis","item_id":"commentary_1","phase":"commentary","output_index":0,"delta":"Checking your runway…"}"#,
      "event: answer_document",
      "data: \(answerEventJSON())",
    ])

    XCTAssertEqual(chunks.count, 2)

    guard case .assistantMessageDelta(let commentary) = chunks[0] else {
      return XCTFail("Expected typed assistant commentary delta")
    }
    XCTAssertEqual(commentary.delta, "Checking your runway…")

    guard case .answerDocument(let event) = chunks[1] else {
      return XCTFail("Expected atomic answer document event")
    }
    XCTAssertEqual(event.runId, "run_123")
    XCTAssertEqual(event.answer.document.plainText, "Runway is 7.5 months")
    XCTAssertEqual(event.answer.attribution.evidence.count, 1)
    XCTAssertEqual(
      event.answer.attribution.evidence.first?.quantity?.decimalValue,
      "7.5"
    )
    XCTAssertEqual(event.answer.attribution.edges.first?.relation, .supports)

    guard let firstBlock = event.answer.document.blocks.first,
      case .paragraph(let paragraph) = firstBlock
    else {
      return XCTFail("Expected typed paragraph block")
    }
    guard case .evidenceValue(let value) = paragraph.inlines[1] else {
      return XCTFail("Expected typed evidence value inline")
    }
    XCTAssertEqual(value.evidenceId, "evidence_runway")
    guard case .citation(let citation) = paragraph.inlines[2] else {
      return XCTFail("Expected typed citation inline")
    }
    XCTAssertEqual(citation.evidenceIds, ["evidence_runway"])
  }

  func testDecoderIgnoresSSEControlFields() throws {
    let chunks = try decode(lines: [
      "event: answer_document",
      "id: evt-4",
      "retry: 1000",
      "data: \(answerEventJSON())",
    ])

    XCTAssertEqual(chunks.count, 1)
    guard case .answerDocument = chunks[0] else {
      return XCTFail("Expected answer document event")
    }
  }

  func testDecoderIgnoresUnknownFutureSSEEventsWithoutTreatingThemAsAnswers() throws {
    let chunks = try decode(lines: [
      "event: rollout_hint",
      #"data: {"detail":"future phased event"}"#,
      "event: answer_document",
      "data: \(answerEventJSON())",
    ])

    XCTAssertEqual(chunks.count, 1)
    guard case .answerDocument = chunks[0] else {
      return XCTFail("Expected only the attributed answer")
    }
  }

  func testBareJSONLineIsRejected() throws {
    var decoder = StreamChunkDecoder(decoder: attributedAnswerDecoder())

    XCTAssertThrowsError(
      try decoder.consume(
        line: #"{"type":"unframed_payload"}"#
      )
    ) { error in
      guard case StreamChunkDecodingError.malformedSSELine = error else {
        return XCTFail("Expected unframed JSON to be rejected")
      }
    }
  }

  func testAnswerDocumentRejectsCrossRunAttribution() {
    XCTAssertThrowsError(
      try decode(lines: [
        "event: answer_document",
        "data: \(answerEventJSON(runId: "run_123", graphRunId: "run_other"))",
      ])
    ) { error in
      XCTAssertEqual(error as? AttributionContractError, .runMismatch)
    }
  }

  func testAnswerDocumentRejectsUnknownSchemaVersion() {
    XCTAssertThrowsError(
      try decode(lines: [
        "event: answer_document",
        "data: \(answerEventJSON(documentSchemaVersion: 2))",
      ])
    )
  }

  func testDecoderRejectsHeaderPayloadEventMismatch() {
    XCTAssertThrowsError(
      try decode(lines: [
        "event: assistant_message_delta",
        #"data: {"event":"assistant_message","run_id":"run_123","sequence":3,"node":"synthesis","item_id":"commentary_1","phase":"commentary","output_index":0,"delta":"Mismatch"}"#,
      ])
    ) { error in
      guard case StreamChunkDecodingError.eventNameMismatch = error else {
        return XCTFail("Expected an event-name protocol violation")
      }
    }
  }

  private func attributedAnswerDecoder() -> JSONDecoder {
    let decoder = JSONDecoder()
    decoder.keyDecodingStrategy = .convertFromSnakeCase
    return decoder
  }
}
