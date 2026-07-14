import { z } from 'zod'

export const AnalysisTextPartSchema = z.object({
  type: z.literal('text'),
  text: z.string(),
})

export const AnalysisRefPartSchema = z.object({
  type: z.literal('ref'),
  fact_id: z.string().min(1),
})

export const AnalysisArtifactRefPartSchema = z.object({
  type: z.literal('artifact_ref'),
  artifact_id: z.string().min(1),
})

export const AnalysisProposalRefPartSchema = z.object({
  type: z.literal('proposal_ref'),
  group_id: z.string().min(1),
})

export const AnalysisPartSchema = z.discriminatedUnion('type', [
  AnalysisTextPartSchema,
  AnalysisRefPartSchema,
  AnalysisArtifactRefPartSchema,
  AnalysisProposalRefPartSchema,
])

export type AnalysisTextPart = z.infer<typeof AnalysisTextPartSchema>
export type AnalysisRefPart = z.infer<typeof AnalysisRefPartSchema>
export type AnalysisArtifactRefPart = z.infer<typeof AnalysisArtifactRefPartSchema>
export type AnalysisProposalRefPart = z.infer<typeof AnalysisProposalRefPartSchema>
export type AnalysisPart = z.infer<typeof AnalysisPartSchema>
