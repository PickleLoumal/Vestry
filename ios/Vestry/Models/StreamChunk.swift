import CryptoKit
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

// MARK: - Attribution contracts

enum QuantityDimension: String, Decodable, Equatable {
  case currency
  case duration
  case percentage
  case ratio
  case rate
  case count
  case scalar
  case shares
}

struct CanonicalQuantity: Decodable, Equatable {
  /// Decimal identity is transported as a string so binary floating-point
  /// conversion can never change a canonical financial quantity.
  let decimalValue: String
  let dimension: QuantityDimension
  let canonicalUnit: String
  let currency: String?
  let perUnit: String?
  let measure: String?
  let entityScope: String?
  let temporalScope: String?
  let aggregation: String?
  let scenarioId: String?
}

enum EvidenceSource: String, Decodable, Equatable {
  case quant
  case calc
  case scout
  case ledger
  case web
  case user
}

enum EvidenceKind: String, Decodable, Equatable {
  case fact
  case quote
  case observation
  case calculation
}

struct SourceRecord: Decodable, Equatable {
  let sourceId: String
  let sourceKind: EvidenceSource
  let title: String
  let sourceRevision: String
  let capturedAt: String?
  let uri: String?
  let contentHash: String
  let metadata: [String: JSONValue]
}

struct EvidenceItem: Decodable, Equatable {
  let evidenceId: String
  let originRunId: String
  let originCallId: String
  let toolName: String
  let source: EvidenceSource
  let kind: EvidenceKind
  let label: String
  let displayValue: String
  let quantity: CanonicalQuantity?
  let sourceRevision: String
  let locator: String
  let capturedAt: String?
  let confidence: Double?
  let fingerprint: String
  let sourceSpanIds: [String]
  let metadata: [String: JSONValue]
}

struct TextEvidenceSpan: Decodable, Equatable {
  let spanId: String
  let sourceId: String
  let sourceRevision: String
  let startByte: Int
  let endByte: Int
  let quote: String
  let quoteHash: String
}

struct StructuredEvidenceSpan: Decodable, Equatable {
  let spanId: String
  let sourceId: String
  let sourceRevision: String
  let locator: String
  let recordKey: String?
  let valueHash: String
}

enum EvidenceSpan: Decodable, Equatable {
  case text(TextEvidenceSpan)
  case structured(StructuredEvidenceSpan)

  private enum CodingKeys: String, CodingKey { case kind }
  private enum Kind: String, Decodable { case text, structured }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    switch try container.decode(Kind.self, forKey: .kind) {
    case .text:
      self = .text(try TextEvidenceSpan(from: decoder))
    case .structured:
      self = .structured(try StructuredEvidenceSpan(from: decoder))
    }
  }
}

enum TextMark: String, Decodable, Equatable {
  case strong
  case emphasis
  case code
  case strikethrough
}

struct TextInline: Decodable, Equatable {
  let nodeId: String
  let text: String
  let marks: [TextMark]
}

struct LinkInline: Decodable, Equatable {
  let nodeId: String
  let href: String
  let text: String
  let title: String?
  let marks: [TextMark]
}

struct InlineMath: Decodable, Equatable {
  let nodeId: String
  let value: String
}

struct BreakInline: Decodable, Equatable {
  let nodeId: String
}

struct EvidenceValueInline: Decodable, Equatable {
  let nodeId: String
  let mentionId: String
  let evidenceId: String
  let claimId: String
  let edgeId: String
  let marks: [TextMark]
}

struct CitationInline: Decodable, Equatable {
  let nodeId: String
  let mentionId: String
  let evidenceIds: [String]
  let claimId: String
  let edgeId: String
}

enum InlineNode: Decodable, Equatable {
  case text(TextInline)
  case link(LinkInline)
  case inlineMath(InlineMath)
  case softBreak(BreakInline)
  case hardBreak(BreakInline)
  case evidenceValue(EvidenceValueInline)
  case citation(CitationInline)

  private enum CodingKeys: String, CodingKey { case type }
  private enum NodeType: String, Decodable {
    case text
    case link
    case inlineMath = "inline_math"
    case softBreak = "soft_break"
    case hardBreak = "hard_break"
    case evidenceValue = "evidence_value"
    case citation
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    switch try container.decode(NodeType.self, forKey: .type) {
    case .text:
      self = .text(try TextInline(from: decoder))
    case .link:
      self = .link(try LinkInline(from: decoder))
    case .inlineMath:
      self = .inlineMath(try InlineMath(from: decoder))
    case .softBreak:
      self = .softBreak(try BreakInline(from: decoder))
    case .hardBreak:
      self = .hardBreak(try BreakInline(from: decoder))
    case .evidenceValue:
      self = .evidenceValue(try EvidenceValueInline(from: decoder))
    case .citation:
      self = .citation(try CitationInline(from: decoder))
    }
  }
}

struct TableCell: Decodable, Equatable {
  let cellId: String
  let inlines: [InlineNode]
}

struct ParagraphBlock: Decodable, Equatable {
  let blockId: String
  let inlines: [InlineNode]
}

struct HeadingBlock: Decodable, Equatable {
  let blockId: String
  let level: Int
  let inlines: [InlineNode]
}

struct CodeBlock: Decodable, Equatable {
  let blockId: String
  let value: String
  let language: String?
}

struct MathBlock: Decodable, Equatable {
  let blockId: String
  let value: String
}

struct ThematicBreakBlock: Decodable, Equatable {
  let blockId: String
}

enum NoticeTone: String, Decodable, Equatable {
  case info
  case warning
  case error
}

struct NoticeBlock: Decodable, Equatable {
  let blockId: String
  let tone: NoticeTone
  let inlines: [InlineNode]
}

struct ArtifactRefBlock: Decodable, Equatable {
  let blockId: String
  let artifactId: String
}

struct ProposalRefBlock: Decodable, Equatable {
  let blockId: String
  let groupId: String
}

struct TableBlock: Decodable, Equatable {
  let blockId: String
  let header: [TableCell]
  let rows: [[TableCell]]
}

struct ListItem: Decodable, Equatable {
  let itemId: String
  let blocks: [AnswerBlock]
}

struct ListBlock: Decodable, Equatable {
  let blockId: String
  let ordered: Bool
  let start: Int?
  let items: [ListItem]
}

struct BlockquoteBlock: Decodable, Equatable {
  let blockId: String
  let blocks: [AnswerBlock]
}

indirect enum AnswerBlock: Decodable, Equatable {
  case paragraph(ParagraphBlock)
  case heading(HeadingBlock)
  case codeBlock(CodeBlock)
  case mathBlock(MathBlock)
  case thematicBreak(ThematicBreakBlock)
  case notice(NoticeBlock)
  case artifactRef(ArtifactRefBlock)
  case proposalRef(ProposalRefBlock)
  case table(TableBlock)
  case list(ListBlock)
  case blockquote(BlockquoteBlock)

  private enum CodingKeys: String, CodingKey { case type }
  private enum BlockType: String, Decodable {
    case paragraph
    case heading
    case codeBlock = "code_block"
    case mathBlock = "math_block"
    case thematicBreak = "thematic_break"
    case notice
    case artifactRef = "artifact_ref"
    case proposalRef = "proposal_ref"
    case table
    case list
    case blockquote
  }

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    switch try container.decode(BlockType.self, forKey: .type) {
    case .paragraph:
      self = .paragraph(try ParagraphBlock(from: decoder))
    case .heading:
      self = .heading(try HeadingBlock(from: decoder))
    case .codeBlock:
      self = .codeBlock(try CodeBlock(from: decoder))
    case .mathBlock:
      self = .mathBlock(try MathBlock(from: decoder))
    case .thematicBreak:
      self = .thematicBreak(try ThematicBreakBlock(from: decoder))
    case .notice:
      self = .notice(try NoticeBlock(from: decoder))
    case .artifactRef:
      self = .artifactRef(try ArtifactRefBlock(from: decoder))
    case .proposalRef:
      self = .proposalRef(try ProposalRefBlock(from: decoder))
    case .table:
      self = .table(try TableBlock(from: decoder))
    case .list:
      self = .list(try ListBlock(from: decoder))
    case .blockquote:
      self = .blockquote(try BlockquoteBlock(from: decoder))
    }
  }
}

enum AnswerVisibility: String, Decodable, Equatable {
  case user
  case transient
}

struct AnswerDocument: Decodable, Equatable {
  let schemaVersion: Int
  let documentId: String
  let revision: Int
  let visibility: AnswerVisibility
  let blocks: [AnswerBlock]
  let plainText: String
  let digest: String

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    schemaVersion = try container.decode(Int.self, forKey: .schemaVersion)
    guard schemaVersion == 1 else {
      throw DecodingError.dataCorruptedError(
        forKey: .schemaVersion,
        in: container,
        debugDescription: "Unsupported AnswerDocument schema version"
      )
    }
    documentId = try container.decode(String.self, forKey: .documentId)
    revision = try container.decode(Int.self, forKey: .revision)
    visibility = try container.decode(AnswerVisibility.self, forKey: .visibility)
    blocks = try container.decode([AnswerBlock].self, forKey: .blocks)
    plainText = try container.decode(String.self, forKey: .plainText)
    digest = try container.decode(String.self, forKey: .digest)
  }

  private enum CodingKeys: String, CodingKey {
    case schemaVersion
    case documentId
    case revision
    case visibility
    case blocks
    case plainText
    case digest
  }
}

struct DocPoint: Decodable, Equatable {
  let blockId: String
  let leafId: String
  let utf8Offset: Int
  let affinity: DocAffinity
}

enum DocAffinity: String, Decodable, Equatable {
  case before
  case after
}

struct AnswerSpan: Decodable, Equatable {
  let spanId: String
  let claimId: String
  let start: DocPoint
  let end: DocPoint
  let quote: String
  let quoteHash: String
}

enum ClaimType: String, Decodable, Equatable {
  case numeric
  case qualitative
  case comparative
  case derived
  case recommendation
}

enum ClaimVerifiability: String, Decodable, Equatable {
  case verifiable
  case interpretive
  case normative
}

struct AtomicClaim: Decodable, Equatable {
  let claimId: String
  let ordinal: Int
  let claimText: String
  let answerSpanId: String
  let claimType: ClaimType
  let verifiability: ClaimVerifiability
  let entityScope: String?
  let temporalScope: String?
  let polarity: ClaimPolarity
}

enum ClaimPolarity: String, Decodable, Equatable {
  case positive
  case negative
}

enum EvidenceRole: String, Decodable, Equatable {
  case premise
  case context
  case counterevidence
}

enum EvidenceNecessity: String, Decodable, Equatable {
  case necessary
  case redundant
  case unknown
}

struct EvidenceBinding: Decodable, Equatable {
  let evidenceId: String
  let mentionIds: [String]
  let evidenceSpanIds: [String]
  let role: EvidenceRole
  let necessity: EvidenceNecessity
}

enum EvidenceRelation: String, Decodable, Equatable {
  case supports
  case contradicts
  case insufficient
}

enum SupportMode: String, Decodable, Equatable {
  case direct
  case derived
  case joint
}

struct ClaimEvidenceEdge: Decodable, Equatable {
  let edgeId: String
  let claimId: String
  let relation: EvidenceRelation
  let supportMode: SupportMode
  let bindings: [EvidenceBinding]
  let formulaId: String?
  let confidence: Double
  let evaluator: String
  let explanation: String?
}

enum ClaimStatus: String, Decodable, Equatable {
  case verifiedDirect = "verified_direct"
  case verifiedDerived = "verified_derived"
  case supportedExternal = "supported_external"
  case unsupported
  case contradicted
  case unverifiable
  case interpretive
}

struct ClaimAssessment: Decodable, Equatable {
  let assessmentId: String
  let claimId: String
  let status: ClaimStatus
  let edgeIds: [String]
  let confidence: Double
  let reasonCodes: [String]
  let authoritative: Bool
}

struct FormulaRecord: Decodable, Equatable {
  let formulaId: String
  let outputEvidenceId: String
  let inputEvidenceIds: [String]
  let expression: String
  let evaluatorVersion: String
  let precision: Int
  let roundingMode: String
}

enum AttributionIssueSeverity: String, Decodable, Equatable {
  case info
  case warning
  case error
}

struct AttributionIssue: Decodable, Equatable {
  let code: String
  let severity: AttributionIssueSeverity
  let message: String
  let claimId: String?
  let evidenceId: String?
  let mentionId: String?
  let spanId: String?
}

struct AttributionMetric: Decodable, Equatable {
  let name: String
  let numerator: Int
  let denominator: Int
  let value: String
}

struct AttributionGraphSnapshot: Decodable, Equatable {
  let schemaVersion: Int
  let graphId: String
  let runId: String
  let sessionId: String
  let documentId: String
  let revision: Int
  let sources: [SourceRecord]
  let evidence: [EvidenceItem]
  let evidenceSpans: [EvidenceSpan]
  let claims: [AtomicClaim]
  let answerSpans: [AnswerSpan]
  let edges: [ClaimEvidenceEdge]
  let assessments: [ClaimAssessment]
  let formulas: [FormulaRecord]
  let issues: [AttributionIssue]
  let metrics: [AttributionMetric]
  let graphHash: String

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    schemaVersion = try container.decode(Int.self, forKey: .schemaVersion)
    guard schemaVersion == 1 else {
      throw DecodingError.dataCorruptedError(
        forKey: .schemaVersion,
        in: container,
        debugDescription: "Unsupported AttributionGraphSnapshot schema version"
      )
    }
    graphId = try container.decode(String.self, forKey: .graphId)
    runId = try container.decode(String.self, forKey: .runId)
    sessionId = try container.decode(String.self, forKey: .sessionId)
    documentId = try container.decode(String.self, forKey: .documentId)
    revision = try container.decode(Int.self, forKey: .revision)
    sources = try container.decode([SourceRecord].self, forKey: .sources)
    evidence = try container.decode([EvidenceItem].self, forKey: .evidence)
    evidenceSpans = try container.decode([EvidenceSpan].self, forKey: .evidenceSpans)
    claims = try container.decode([AtomicClaim].self, forKey: .claims)
    answerSpans = try container.decode([AnswerSpan].self, forKey: .answerSpans)
    edges = try container.decode([ClaimEvidenceEdge].self, forKey: .edges)
    assessments = try container.decode([ClaimAssessment].self, forKey: .assessments)
    formulas = try container.decode([FormulaRecord].self, forKey: .formulas)
    issues = try container.decode([AttributionIssue].self, forKey: .issues)
    metrics = try container.decode([AttributionMetric].self, forKey: .metrics)
    graphHash = try container.decode(String.self, forKey: .graphHash)
  }

  private enum CodingKeys: String, CodingKey {
    case schemaVersion
    case graphId
    case runId
    case sessionId
    case documentId
    case revision
    case sources
    case evidence
    case evidenceSpans
    case claims
    case answerSpans
    case edges
    case assessments
    case formulas
    case issues
    case metrics
    case graphHash
  }
}

struct AttributedAnswer: Equatable {
  let document: AnswerDocument
  let attribution: AttributionGraphSnapshot

  init(document: AnswerDocument, attribution: AttributionGraphSnapshot) throws {
    guard document.documentId == attribution.documentId else {
      throw AttributionContractError.documentMismatch
    }
    guard document.revision == attribution.revision else {
      throw AttributionContractError.revisionMismatch
    }
    guard Self.isHash(document.digest), Self.isHash(attribution.graphHash) else {
      throw AttributionContractError.invalidHash
    }

    try Self.validateGraph(attribution)

    let evidenceIds = Set(attribution.evidence.map(\.evidenceId))
    guard evidenceIds.count == attribution.evidence.count else {
      throw AttributionContractError.duplicateIdentifier
    }
    let claimIds = Set(attribution.claims.map(\.claimId))
    guard claimIds.count == attribution.claims.count else {
      throw AttributionContractError.duplicateIdentifier
    }
    var edges: [String: ClaimEvidenceEdge] = [:]
    for edge in attribution.edges {
      guard edges.updateValue(edge, forKey: edge.edgeId) == nil else {
        throw AttributionContractError.duplicateIdentifier
      }
    }
    try Self.validateReferences(
      blocks: document.blocks,
      evidenceIds: evidenceIds,
      claimIds: claimIds,
      edges: edges
    )
    let evidence = Dictionary(
      uniqueKeysWithValues: attribution.evidence.map { ($0.evidenceId, $0) }
    )
    guard try Self.plainText(for: document.blocks, evidence: evidence) == document.plainText else {
      throw AttributionContractError.plainTextMismatch
    }
    try Self.validateAnswerSpans(
      document: document,
      attribution: attribution,
      evidence: evidence
    )

    self.document = document
    self.attribution = attribution
  }

  private static func validateGraph(_ graph: AttributionGraphSnapshot) throws {
    let sourceIds = try uniqueIds(graph.sources.map(\.sourceId))
    let evidenceIds = try uniqueIds(graph.evidence.map(\.evidenceId))
    let claimIds = try uniqueIds(graph.claims.map(\.claimId))
    let answerSpanIds = try uniqueIds(graph.answerSpans.map(\.spanId))
    let edgeIds = try uniqueIds(graph.edges.map(\.edgeId))
    let formulaIds = try uniqueIds(graph.formulas.map(\.formulaId))
    _ = try uniqueIds(graph.assessments.map(\.assessmentId))

    var sourceRevisions: [String: String] = [:]
    for source in graph.sources {
      guard isHash(source.contentHash) else {
        throw AttributionContractError.invalidHash
      }
      sourceRevisions[source.sourceId] = source.sourceRevision
    }

    var evidenceSpanIds: Set<String> = []
    for span in graph.evidenceSpans {
      let spanId: String
      let sourceId: String
      let sourceRevision: String
      switch span {
      case .text(let value):
        spanId = value.spanId
        sourceId = value.sourceId
        sourceRevision = value.sourceRevision
        guard value.endByte >= value.startByte,
          value.quoteHash == sha256(value.quote)
        else {
          throw AttributionContractError.invalidEvidenceSpan
        }
      case .structured(let value):
        spanId = value.spanId
        sourceId = value.sourceId
        sourceRevision = value.sourceRevision
        guard isHash(value.valueHash) else {
          throw AttributionContractError.invalidEvidenceSpan
        }
      }
      guard !spanId.isEmpty, evidenceSpanIds.insert(spanId).inserted else {
        throw AttributionContractError.duplicateIdentifier
      }
      guard sourceIds.contains(sourceId) else {
        throw AttributionContractError.unknownSource
      }
      guard sourceRevisions[sourceId] == sourceRevision else {
        throw AttributionContractError.sourceRevisionMismatch
      }
    }

    var evidenceById: [String: EvidenceItem] = [:]
    for item in graph.evidence {
      guard isHash(item.fingerprint), !item.sourceSpanIds.isEmpty,
        Set(item.sourceSpanIds).count == item.sourceSpanIds.count,
        Set(item.sourceSpanIds).isSubset(of: evidenceSpanIds)
      else {
        throw AttributionContractError.invalidEvidence
      }
      if let quantity = item.quantity {
        try validateQuantity(quantity)
      }
      evidenceById[item.evidenceId] = item
    }

    let answerSpanById = Dictionary(
      uniqueKeysWithValues: graph.answerSpans.map { ($0.spanId, $0) }
    )
    for claim in graph.claims {
      guard let span = answerSpanById[claim.answerSpanId],
        span.claimId == claim.claimId
      else {
        throw AttributionContractError.unknownAnswerSpan
      }
    }
    for span in graph.answerSpans {
      guard claimIds.contains(span.claimId),
        span.start.blockId == span.end.blockId,
        span.quoteHash == sha256(span.quote)
      else {
        throw AttributionContractError.invalidAnswerSpan
      }
    }

    let formulaById = Dictionary(
      uniqueKeysWithValues: graph.formulas.map { ($0.formulaId, $0) }
    )
    var formulaByOutput: [String: FormulaRecord] = [:]
    for formula in graph.formulas {
      guard evidenceIds.contains(formula.outputEvidenceId),
        !formula.inputEvidenceIds.isEmpty,
        Set(formula.inputEvidenceIds).isSubset(of: evidenceIds),
        !formula.inputEvidenceIds.contains(formula.outputEvidenceId),
        formula.precision > 0,
        formulaByOutput.updateValue(formula, forKey: formula.outputEvidenceId) == nil
      else {
        throw AttributionContractError.invalidFormula
      }
    }
    let calculationIds = Set(
      graph.evidence.filter { $0.kind == .calculation }.map(\.evidenceId)
    )
    guard calculationIds == Set(formulaByOutput.keys) else {
      throw AttributionContractError.invalidFormula
    }
    try validateFormulaDAG(formulaByOutput)

    for edge in graph.edges {
      guard claimIds.contains(edge.claimId), (0...1).contains(edge.confidence) else {
        throw AttributionContractError.invalidClaimEdge
      }
      if edge.relation != .insufficient && edge.bindings.isEmpty {
        throw AttributionContractError.invalidClaimEdge
      }
      if edge.supportMode == .joint && edge.bindings.count < 2 {
        throw AttributionContractError.invalidClaimEdge
      }
      if edge.supportMode == .derived {
        guard let formulaId = edge.formulaId, formulaById[formulaId] != nil else {
          throw AttributionContractError.unknownFormula
        }
      } else if edge.formulaId != nil {
        throw AttributionContractError.invalidFormula
      }
      for binding in edge.bindings {
        guard let item = evidenceById[binding.evidenceId],
          !binding.mentionIds.isEmpty,
          Set(binding.mentionIds).count == binding.mentionIds.count,
          !binding.evidenceSpanIds.isEmpty,
          Set(binding.evidenceSpanIds).isSubset(of: Set(item.sourceSpanIds))
        else {
          throw AttributionContractError.invalidEvidenceBinding
        }
      }
    }

    var authoritativeClaims: Set<String> = []
    for assessment in graph.assessments {
      guard claimIds.contains(assessment.claimId),
        Set(assessment.edgeIds).isSubset(of: edgeIds),
        (0...1).contains(assessment.confidence)
      else {
        throw AttributionContractError.invalidAssessment
      }
      if assessment.authoritative {
        authoritativeClaims.insert(assessment.claimId)
      }
    }
    for claim in graph.claims
    where claim.verifiability == .verifiable && !authoritativeClaims.contains(claim.claimId) {
      throw AttributionContractError.missingAssessment
    }

    _ = answerSpanIds
    _ = formulaIds
  }

  private static func uniqueIds(_ identifiers: [String]) throws -> Set<String> {
    let result = Set(identifiers)
    guard result.count == identifiers.count,
      identifiers.allSatisfy({ !$0.isEmpty })
    else {
      throw AttributionContractError.duplicateIdentifier
    }
    return result
  }

  private static func validateQuantity(_ quantity: CanonicalQuantity) throws {
    guard
      quantity.decimalValue.range(
        of: #"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$"#,
        options: .regularExpression
      ) != nil
    else {
      throw AttributionContractError.invalidQuantity
    }
    if quantity.dimension == .currency {
      guard let currency = quantity.currency,
        currency.count == 3,
        currency == currency.uppercased(),
        quantity.canonicalUnit == currency
      else {
        throw AttributionContractError.invalidQuantity
      }
    } else if quantity.currency != nil {
      throw AttributionContractError.invalidQuantity
    }
  }

  private static func validateFormulaDAG(
    _ formulaByOutput: [String: FormulaRecord]
  ) throws {
    var visiting: Set<String> = []
    var visited: Set<String> = []

    func visit(_ outputId: String) throws {
      guard !visiting.contains(outputId) else {
        throw AttributionContractError.cyclicFormula
      }
      guard !visited.contains(outputId), let formula = formulaByOutput[outputId] else {
        return
      }
      visiting.insert(outputId)
      for inputId in formula.inputEvidenceIds where formulaByOutput[inputId] != nil {
        try visit(inputId)
      }
      visiting.remove(outputId)
      visited.insert(outputId)
    }

    for outputId in formulaByOutput.keys {
      try visit(outputId)
    }
  }

  private static func validateReferences(
    blocks: [AnswerBlock],
    evidenceIds: Set<String>,
    claimIds: Set<String>,
    edges: [String: ClaimEvidenceEdge]
  ) throws {
    for block in blocks {
      switch block {
      case .paragraph(let value):
        try validateInlines(
          value.inlines, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
      case .heading(let value):
        try validateInlines(
          value.inlines, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
      case .notice(let value):
        try validateInlines(
          value.inlines, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
      case .table(let value):
        for cell in value.header + value.rows.flatMap({ $0 }) {
          try validateInlines(
            cell.inlines, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
        }
      case .list(let value):
        for item in value.items {
          try validateReferences(
            blocks: item.blocks, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
        }
      case .blockquote(let value):
        try validateReferences(
          blocks: value.blocks, evidenceIds: evidenceIds, claimIds: claimIds, edges: edges)
      case .codeBlock, .mathBlock, .thematicBreak, .artifactRef, .proposalRef:
        break
      }
    }
  }

  private static func validateInlines(
    _ inlines: [InlineNode],
    evidenceIds: Set<String>,
    claimIds: Set<String>,
    edges: [String: ClaimEvidenceEdge]
  ) throws {
    for inline in inlines {
      let references:
        (
          evidence: Set<String>,
          claim: String,
          edge: String,
          mention: String
        )?
      switch inline {
      case .evidenceValue(let value):
        references = (
          [value.evidenceId],
          value.claimId,
          value.edgeId,
          value.mentionId
        )
      case .citation(let value):
        references = (
          Set(value.evidenceIds),
          value.claimId,
          value.edgeId,
          value.mentionId
        )
      default:
        references = nil
      }
      guard let references else { continue }
      guard references.evidence.isSubset(of: evidenceIds) else {
        throw AttributionContractError.unknownEvidence
      }
      guard claimIds.contains(references.claim),
        let edge = edges[references.edge],
        edge.claimId == references.claim
      else {
        throw AttributionContractError.invalidClaimEdge
      }
      let boundEvidence = Set(
        edge.bindings
          .filter { $0.mentionIds.contains(references.mention) }
          .map(\.evidenceId)
      )
      guard !references.mention.isEmpty,
        references.evidence.isSubset(of: boundEvidence)
      else {
        throw AttributionContractError.invalidMentionBinding
      }
    }
  }

  private static func plainText(
    for blocks: [AnswerBlock],
    evidence: [String: EvidenceItem]
  ) throws -> String {
    var parts: [String] = []
    for block in blocks {
      let part: String
      switch block {
      case .paragraph(let value):
        part = try visibleText(value.inlines, evidence: evidence)
      case .heading(let value):
        part = try visibleText(value.inlines, evidence: evidence)
      case .codeBlock(let value):
        part = value.value
      case .mathBlock(let value):
        part = value.value
      case .table(let value):
        part = try (value.header + value.rows.flatMap({ $0 }))
          .map { try visibleText($0.inlines, evidence: evidence) }
          .joined(separator: "\n")
      case .list(let value):
        part = try value.items
          .map { try plainText(for: $0.blocks, evidence: evidence) }
          .joined(separator: "\n")
      case .blockquote(let value):
        part = try plainText(for: value.blocks, evidence: evidence)
      case .thematicBreak, .notice, .artifactRef, .proposalRef:
        part = ""
      }
      if !part.isEmpty {
        parts.append(part)
      }
    }
    return parts.joined(separator: "\n\n")
  }

  private struct DocumentIndex {
    var blockIds: Set<String> = []
    var leafIds: Set<String> = []
    var mentionIds: Set<String> = []
    var blockLeaves: [String: [(id: String, text: String)]] = [:]
  }

  private static func validateAnswerSpans(
    document: AnswerDocument,
    attribution: AttributionGraphSnapshot,
    evidence: [String: EvidenceItem]
  ) throws {
    var index = DocumentIndex()
    try collectDocumentIndex(
      document.blocks,
      evidence: evidence,
      index: &index
    )
    for edge in attribution.edges {
      for binding in edge.bindings
      where !Set(binding.mentionIds).isSubset(of: index.mentionIds) {
        throw AttributionContractError.invalidMentionBinding
      }
    }
    let claims = Dictionary(
      uniqueKeysWithValues: attribution.claims.map { ($0.claimId, $0) }
    )
    for span in attribution.answerSpans {
      guard let leaves = index.blockLeaves[span.start.blockId],
        let startIndex = leaves.firstIndex(where: { $0.id == span.start.leafId }),
        let endIndex = leaves.firstIndex(where: { $0.id == span.end.leafId }),
        endIndex >= startIndex
      else {
        throw AttributionContractError.invalidAnswerSpan
      }
      var quote = ""
      for leafIndex in startIndex...endIndex {
        let bytes = Array(leaves[leafIndex].text.utf8)
        let left = leafIndex == startIndex ? span.start.utf8Offset : 0
        let right = leafIndex == endIndex ? span.end.utf8Offset : bytes.count
        guard left >= 0, right >= left, right <= bytes.count,
          let fragment = String(bytes: bytes[left..<right], encoding: .utf8)
        else {
          throw AttributionContractError.invalidAnswerSpan
        }
        quote += fragment
      }
      guard quote == span.quote,
        claims[span.claimId]?.claimText == quote
      else {
        throw AttributionContractError.invalidAnswerSpan
      }
    }
  }

  private static func collectDocumentIndex(
    _ blocks: [AnswerBlock],
    evidence: [String: EvidenceItem],
    index: inout DocumentIndex
  ) throws {
    for block in blocks {
      let blockId: String
      let inlines: [InlineNode]
      switch block {
      case .paragraph(let value):
        blockId = value.blockId
        inlines = value.inlines
      case .heading(let value):
        blockId = value.blockId
        inlines = value.inlines
      case .notice(let value):
        blockId = value.blockId
        inlines = value.inlines
      case .table(let value):
        blockId = value.blockId
        inlines = (value.header + value.rows.flatMap({ $0 })).flatMap(\.inlines)
      case .codeBlock(let value):
        blockId = value.blockId
        inlines = []
      case .mathBlock(let value):
        blockId = value.blockId
        inlines = []
      case .thematicBreak(let value):
        blockId = value.blockId
        inlines = []
      case .artifactRef(let value):
        blockId = value.blockId
        inlines = []
      case .proposalRef(let value):
        blockId = value.blockId
        inlines = []
      case .list(let value):
        blockId = value.blockId
        inlines = []
      case .blockquote(let value):
        blockId = value.blockId
        inlines = []
      }
      guard !blockId.isEmpty, index.blockIds.insert(blockId).inserted else {
        throw AttributionContractError.duplicateIdentifier
      }

      for inline in inlines {
        let nodeId: String
        let mentionId: String?
        switch inline {
        case .text(let value):
          nodeId = value.nodeId
          mentionId = nil
        case .link(let value):
          nodeId = value.nodeId
          mentionId = nil
        case .inlineMath(let value):
          nodeId = value.nodeId
          mentionId = nil
        case .softBreak(let value), .hardBreak(let value):
          nodeId = value.nodeId
          mentionId = nil
        case .evidenceValue(let value):
          nodeId = value.nodeId
          mentionId = value.mentionId
        case .citation(let value):
          nodeId = value.nodeId
          mentionId = value.mentionId
        }
        guard !nodeId.isEmpty, index.leafIds.insert(nodeId).inserted else {
          throw AttributionContractError.duplicateIdentifier
        }
        if let mentionId {
          guard !mentionId.isEmpty, index.mentionIds.insert(mentionId).inserted else {
            throw AttributionContractError.duplicateIdentifier
          }
        }
        let text = try visibleText([inline], evidence: evidence)
        index.blockLeaves[blockId, default: []].append((nodeId, text))
      }

      switch block {
      case .list(let value):
        for item in value.items {
          try collectDocumentIndex(item.blocks, evidence: evidence, index: &index)
        }
      case .blockquote(let value):
        try collectDocumentIndex(value.blocks, evidence: evidence, index: &index)
      default:
        break
      }
    }
  }

  private static func visibleText(
    _ inlines: [InlineNode],
    evidence: [String: EvidenceItem]
  ) throws -> String {
    try inlines.map { inline in
      switch inline {
      case .text(let value):
        return value.text
      case .link(let value):
        return value.text
      case .inlineMath(let value):
        return value.value
      case .softBreak, .hardBreak:
        return "\n"
      case .evidenceValue(let value):
        guard let item = evidence[value.evidenceId] else {
          throw AttributionContractError.unknownEvidence
        }
        return item.displayValue
      case .citation:
        return ""
      }
    }.joined()
  }

  private static func isHash(_ value: String) -> Bool {
    value.count == 64
      && value.allSatisfy { "0123456789abcdef".contains($0) }
  }

  private static func sha256(_ value: String) -> String {
    SHA256.hash(data: Data(value.utf8))
      .map { String(format: "%02x", $0) }
      .joined()
  }
}

enum AttributionContractError: Error, Equatable {
  case documentMismatch
  case revisionMismatch
  case runMismatch
  case duplicateIdentifier
  case invalidHash
  case unknownSource
  case sourceRevisionMismatch
  case invalidEvidence
  case invalidEvidenceSpan
  case unknownEvidenceSpan
  case unknownEvidence
  case unknownClaim
  case unknownAnswerSpan
  case invalidAnswerSpan
  case invalidClaimEdge
  case invalidEvidenceBinding
  case invalidMentionBinding
  case unknownFormula
  case invalidFormula
  case cyclicFormula
  case invalidAssessment
  case missingAssessment
  case invalidQuantity
  case plainTextMismatch
}

// MARK: - Runtime stream contracts

enum RuntimePhaseStatus: String, Decodable, Equatable {
  case started
  case completed
  case failed
}

struct PhaseChunk: Decodable, Equatable {
  let event: String
  let runId: String
  let sequence: Int
  let node: String?
  let phase: String
  let status: RuntimePhaseStatus
  let message: String?
  let metadata: [String: JSONValue]
}

struct WorkUpdateChunk: Decodable, Equatable {
  let event: String
  let runId: String
  let sequence: Int
  let node: String?
  let itemId: String
  let providerTurn: Int
  let state: String
  let labelKey: String
  let relatedCallIds: [String]
  let source: String
}

enum AssistantMessagePhase: String, Decodable, Equatable {
  case commentary
}

struct AssistantMessageDeltaChunk: Decodable, Equatable {
  let event: String
  let runId: String
  let sequence: Int
  let node: String?
  let itemId: String
  let phase: AssistantMessagePhase
  let outputIndex: Int
  let delta: String
}

struct AssistantMessageChunk: Decodable, Equatable {
  let event: String
  let runId: String
  let sequence: Int
  let node: String?
  let itemId: String
  let phase: AssistantMessagePhase
  let text: String
  let outputIndex: Int
}

struct AnswerDocumentEvent: Decodable, Equatable {
  let event: String
  let runId: String
  let sequence: Int
  let node: String?
  let answer: AttributedAnswer

  init(from decoder: Decoder) throws {
    let container = try decoder.container(keyedBy: CodingKeys.self)
    event = try container.decode(String.self, forKey: .event)
    guard event == "answer_document" else {
      throw DecodingError.dataCorruptedError(
        forKey: .event,
        in: container,
        debugDescription: "Expected answer_document event"
      )
    }
    runId = try container.decode(String.self, forKey: .runId)
    sequence = try container.decode(Int.self, forKey: .sequence)
    node = try container.decodeIfPresent(String.self, forKey: .node)
    let document = try container.decode(AnswerDocument.self, forKey: .document)
    let attribution = try container.decode(AttributionGraphSnapshot.self, forKey: .attribution)
    guard runId == attribution.runId else {
      throw AttributionContractError.runMismatch
    }
    answer = try AttributedAnswer(document: document, attribution: attribution)
  }

  private enum CodingKeys: String, CodingKey {
    case event
    case runId
    case sequence
    case node
    case document
    case attribution
  }
}

struct RunFailure: Decodable, Equatable {
  let code: String?
  let message: String
  let retryable: Bool
  let details: [String: JSONValue]
}

private struct RunFailedEvent: Decodable {
  let event: String
  let error: RunFailure
}

enum StreamChunkDecodingError: Error, LocalizedError, Equatable {
  case malformedSSELine(String)
  case missingEventName
  case unsupportedSSEEvent(String)
  case eventNameMismatch(header: String, payload: String)

  var errorDescription: String? {
    switch self {
    case .malformedSSELine(let line):
      return "Malformed SSE line: \(line)"
    case .missingEventName:
      return "SSE data arrived without an event name"
    case .unsupportedSSEEvent(let event):
      return "Unsupported SSE event: \(event)"
    case .eventNameMismatch(let header, let payload):
      return "SSE event header \(header) differs from payload event \(payload)"
    }
  }
}

enum StreamChunk: Equatable {
  case phase(PhaseChunk)
  case workUpdate(WorkUpdateChunk)
  case assistantMessageDelta(AssistantMessageDeltaChunk)
  case assistantMessage(AssistantMessageChunk)
  case answerDocument(AnswerDocumentEvent)
  case error(RunFailure)

  static func decodeSSEFrame(
    event: String,
    data: Data,
    decoder: JSONDecoder
  ) throws -> StreamChunk {
    switch event {
    case "phase":
      let payload = try decoder.decode(PhaseChunk.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .phase(payload)
    case "work_update":
      let payload = try decoder.decode(WorkUpdateChunk.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .workUpdate(payload)
    case "assistant_message_delta":
      let payload = try decoder.decode(AssistantMessageDeltaChunk.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .assistantMessageDelta(payload)
    case "assistant_message":
      let payload = try decoder.decode(AssistantMessageChunk.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .assistantMessage(payload)
    case "answer_document":
      let payload = try decoder.decode(AnswerDocumentEvent.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .answerDocument(payload)
    case "run_failed":
      let payload = try decoder.decode(RunFailedEvent.self, from: data)
      try validateEventName(header: event, payload: payload.event)
      return .error(payload.error)
    default:
      throw StreamChunkDecodingError.unsupportedSSEEvent(event)
    }
  }

  private static func validateEventName(header: String, payload: String) throws {
    guard header == payload else {
      throw StreamChunkDecodingError.eventNameMismatch(
        header: header,
        payload: payload
      )
    }
  }
}

struct StreamChunkDecoder {
  private let decoder: JSONDecoder
  private var currentEvent: String?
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
      currentEvent = String(line.dropFirst("event:".count))
        .trimmingCharacters(in: .whitespaces)
      return emitted
    }

    if line.hasPrefix("data:") {
      guard currentEvent != nil else {
        throw StreamChunkDecodingError.missingEventName
      }
      let rawValue = String(line.dropFirst("data:".count))
      dataLines.append(rawValue.hasPrefix(" ") ? String(rawValue.dropFirst()) : rawValue)
      return []
    }

    if line.hasPrefix("id:") || line.hasPrefix("retry:") {
      return []
    }

    throw StreamChunkDecodingError.malformedSSELine(line)
  }

  mutating func finish() throws -> [StreamChunk] {
    try flushPendingFrame()
  }

  private mutating func flushPendingFrame() throws -> [StreamChunk] {
    guard !dataLines.isEmpty else {
      currentEvent = nil
      return []
    }
    guard let event = currentEvent, !event.isEmpty else {
      throw StreamChunkDecodingError.missingEventName
    }

    let payload = dataLines.joined(separator: "\n")
    dataLines.removeAll()
    currentEvent = nil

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
