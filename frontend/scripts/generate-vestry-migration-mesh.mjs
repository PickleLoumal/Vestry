import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import * as three from 'three'

const scriptDirectory = path.dirname(fileURLToPath(import.meta.url))
const frontendDirectory = path.resolve(scriptDirectory, '..')
const sourcePath = path.join(frontendDirectory, 'src/assets/icons/vestry-logo.svg')
const outputPath = path.join(frontendDirectory, 'public/codex-migration/vestry-logo-3d-mesh.bin')

const source = fs.readFileSync(sourcePath, 'utf8')
const pathData = [...source.matchAll(/<path\s+d="([^"]+)"/g)].map((match) => match[1])

if (pathData.length !== 5) {
  throw new Error(`Expected five Vestry logo facets, found ${pathData.length}`)
}

function parseShape(data) {
  const tokens = data.match(/[MLCZ]|-?\d*\.?\d+(?:e[-+]?\d+)?/gi) ?? []
  const shape = new three.Shape()
  let index = 0

  while (index < tokens.length) {
    const command = tokens[index++]
    if (command === 'M') {
      shape.moveTo(Number(tokens[index++]), -Number(tokens[index++]))
    } else if (command === 'L') {
      shape.lineTo(Number(tokens[index++]), -Number(tokens[index++]))
    } else if (command === 'C') {
      shape.bezierCurveTo(
        Number(tokens[index++]),
        -Number(tokens[index++]),
        Number(tokens[index++]),
        -Number(tokens[index++]),
        Number(tokens[index++]),
        -Number(tokens[index++])
      )
    } else if (command === 'Z') {
      shape.closePath()
    } else {
      throw new Error(`Unsupported SVG path command: ${command}`)
    }
  }

  return shape
}

const geometries = pathData.map(
  (data) =>
    new three.ExtrudeGeometry(parseShape(data), {
      bevelEnabled: true,
      bevelSegments: 5,
      bevelSize: 2.8,
      bevelThickness: 3.2,
      curveSegments: 18,
      depth: 24,
      steps: 1,
    })
)

const positions = []
const normals = []
const indices = []

for (const [facetIndex, geometry] of geometries.entries()) {
  geometry.computeVertexNormals()
  const position = geometry.getAttribute('position')
  const normal = geometry.getAttribute('normal')
  const baseIndex = positions.length / 3

  for (let vertex = 0; vertex < position.count; vertex += 1) {
    positions.push(
      (position.getX(vertex) - 185.75) / 137,
      (position.getY(vertex) + 207.5) / 137,
      (position.getZ(vertex) - 12) / 137
    )
    const materialEmphasis = facetIndex === 2 ? 1 : 0.34
    normals.push(
      normal.getX(vertex) * materialEmphasis,
      normal.getY(vertex) * materialEmphasis,
      normal.getZ(vertex) * materialEmphasis
    )
    indices.push(baseIndex + vertex)
  }

  geometry.dispose()
}

const vertexCount = positions.length / 3
const indexCount = indices.length
const vertexOffset = 64
const indexOffset = vertexOffset + vertexCount * 12
const output = Buffer.alloc(indexOffset + indexCount * Uint32Array.BYTES_PER_ELEMENT)

output.write('BLMS', 0, 'ascii')
output.writeUInt32LE(2, 4)
output.writeUInt32LE(vertexCount, 8)
output.writeUInt32LE(indexCount, 12)
output.writeUInt32LE(12, 16)
output.writeUInt32LE(vertexOffset, 20)
output.writeUInt32LE(indexOffset, 24)
output.writeUInt32LE(3, 28)

const quantize = (value) => Math.round(three.MathUtils.clamp(value, -1, 1) * 32767)

for (let vertex = 0; vertex < vertexCount; vertex += 1) {
  const offset = vertexOffset + vertex * 12
  output.writeInt16LE(quantize(positions[vertex * 3]), offset)
  output.writeInt16LE(quantize(positions[vertex * 3 + 1]), offset + 2)
  output.writeInt16LE(quantize(positions[vertex * 3 + 2]), offset + 4)
  output.writeInt16LE(quantize(normals[vertex * 3]), offset + 6)
  output.writeInt16LE(quantize(normals[vertex * 3 + 1]), offset + 8)
  output.writeInt16LE(quantize(normals[vertex * 3 + 2]), offset + 10)
}

for (let index = 0; index < indexCount; index += 1) {
  output.writeUInt32LE(indices[index], indexOffset + index * 4)
}

fs.writeFileSync(outputPath, output)
console.info(`Generated ${path.relative(frontendDirectory, outputPath)} (${vertexCount} vertices)`)
