// Execute the pinned upstream composer; adapt its decision context to native Jev.
// Evaluation stays in Python, retaining Vestry's native credentials and usage.
import { createInterface } from 'node:readline'
import { defineCatalog, experimental_composeSpec } from '@json-render/core'
import { schema } from '@json-render/react/schema'
import { z } from 'zod/v4'

const catalog = defineCatalog(schema, {
  components: {
    Stack: { props: z.object({}), slots: ['default'] },
    Grid: {
      props: z.object({ columns: z.union([z.literal(2), z.literal(3)]) }),
      slots: ['default'],
    },
    LineChart: { props: z.object({ datasetId: z.string() }) },
    PieChart: { props: z.object({ datasetId: z.string() }) },
  },
  actions: {},
})
const input = createInterface({ input: process.stdin })
const lines = input[Symbol.asyncIterator]()
const read = async () => {
  const line = await lines.next()
  if (line.done) throw new Error('Composition owner disconnected')
  return JSON.parse(line.value)
}
const send = (message) => process.stdout.write(`${JSON.stringify(message)}\n`)

function describePlacement(state, questions) {
  const nodes = state.selected_elements
  if (!nodes) return
  // Upstream places the root first. Repeated recipes otherwise have identical
  // descriptions, so Jev cannot distinguish e.g. the left and right Stack.
  const labels = new Map([
    [nodes[0].id, `Outermost root container for the entire view: ${nodes[0].content}`],
  ])
  const groups = new Map()
  for (const node of nodes.slice(1)) {
    if (!catalog.data.components[node.type]?.slots?.length) continue
    const key = JSON.stringify([node.type, node.content])
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(node)
  }
  for (const group of groups.values())
    group.forEach((node, index) => {
      labels.set(
        node.id,
        `Group ${index + 1} of ${group.length} of this layout in reading order (left to right, top to bottom): ${node.content}`
      )
    })
  for (const node of nodes) node.content = labels.get(node.id) ?? node.content
  for (const [key, question] of Object.entries(questions)) {
    if (!key.startsWith('parent_')) continue
    const target = nodes.find((node) => node.id === key.slice(7))
    question.instructions = `Choose the final parent for ${target.content}. Follow the requested grouping. ${question.instructions}`
    question.criteria = Object.fromEntries(
      Object.entries(question.criteria).map(([id, description]) => [
        id,
        `${labels.get(id.split(':')[0]) ?? description}; slot default`,
      ])
    )
  }
}

function compactLayout(spec) {
  // Our Stack has no props, actions, bindings or decoration. With one child it
  // adds neither a gap nor a column. Removing only this identity wrapper keeps
  // chart IDs, order, values, and actual multi-child groups intact. A Grid must
  // never be collapsed: even one child occupies only a fraction of its width.
  function visit(id, root = false) {
    const element = spec.elements[id]
    element.children = (element.children ?? []).map((child) => visit(child))
    if (element.type === 'Stack' && element.children.length === 1) {
      const child = element.children[0]
      if (!root || ['Stack', 'Grid'].includes(spec.elements[child].type)) {
        delete spec.elements[id]
        return child
      }
    }
    return id
  }
  spec.root = visit(spec.root, true)
}

async function main() {
  try {
    const options = await read()
    for await (const event of experimental_composeSpec({
      ...options,
      catalog,
      evaluate: async ({ state, questions }) => {
        describePlacement(state, questions)
        send({ type: 'evaluate', state, questions })
        return await read()
      },
    })) {
      // Events contain private snapshots; this never mutates the composer's tree.
      if (event.spec) compactLayout(event.spec)
      send({ type: 'event', event })
    }
  } catch (error) {
    send({ type: 'error', message: error.message })
    process.exitCode = 1
  } finally {
    input.close()
  }
}

void main()
