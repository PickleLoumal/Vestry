import ts from 'typescript'
import { readFileSync, writeFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

// Orval can append extracted scalar constraints after schemas that use them.
// Move only dependency-free literals with forward references, preserving all schemas.
export function orderZodConstants(source) {
  const file = ts.createSourceFile('schemas.ts', source, ts.ScriptTarget.Latest, true)
  const moves = []
  for (const statement of file.statements) {
    if (!ts.isVariableStatement(statement) || statement.declarationList.declarations.length !== 1) continue
    const declaration = statement.declarationList.declarations[0]
    const value = declaration.initializer
    if (!ts.isIdentifier(declaration.name) || !value) continue
    const literal = ts.isNumericLiteral(value) || ts.isStringLiteral(value) ||
      [ts.SyntaxKind.TrueKeyword, ts.SyntaxKind.FalseKeyword, ts.SyntaxKind.NullKeyword].includes(value.kind) ||
      (ts.isPrefixUnaryExpression(value) && ts.isNumericLiteral(value.operand))
    if (!literal) continue
    let referencedBefore = false
    const visit = (node) => {
      if (node.pos >= statement.pos) return
      if (ts.isIdentifier(node) && node.text === declaration.name.text) referencedBefore = true
      ts.forEachChild(node, visit)
    }
    for (const previous of file.statements) {
      if (previous === statement) break
      visit(previous)
    }
    if (referencedBefore) moves.push({ start: statement.getStart(file), end: statement.end })
  }
  if (!moves.length) return source
  const insertion = file.statements.find((node) => !ts.isImportDeclaration(node))?.getStart(file) ?? 0
  const declarations = moves.map(({ start, end }) => source.slice(start, end)).join('\n\n')
  let result = source
  for (const { start, end } of moves.toReversed()) result = result.slice(0, start) + result.slice(end)
  return result.slice(0, insertion) + declarations + '\n\n' + result.slice(insertion)
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  const path = resolve('src/shared/api/generated/zod/index.ts')
  const source = readFileSync(path, 'utf8')
  const result = orderZodConstants(source)
  if (result !== source) writeFileSync(path, result)
}
