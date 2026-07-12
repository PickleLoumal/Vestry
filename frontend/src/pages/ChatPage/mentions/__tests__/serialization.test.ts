import {
  $createLineBreakNode,
  $createParagraphNode,
  $createTextNode,
  $getRoot,
  createEditor,
} from 'lexical'
import { describe, expect, it } from 'vitest'

import { serializeCurrentEditor } from '../serialization'

describe('serializeCurrentEditor', () => {
  it('preserves soft line breaks in the submitted query', () => {
    const editor = createEditor({ namespace: 'ChatComposerSerializationTest' })
    let serialized = ''

    editor.update(
      () => {
        const paragraph = $createParagraphNode().append(
          $createTextNode('First section'),
          $createLineBreakNode(),
          $createLineBreakNode(),
          $createTextNode('Second section')
        )
        $getRoot().append(paragraph)
        serialized = serializeCurrentEditor().query
      },
      { discrete: true }
    )

    expect(serialized).toBe('First section\n\nSecond section')
  })

  it('preserves paragraph boundaries in the submitted query', () => {
    const editor = createEditor({ namespace: 'ChatComposerParagraphSerializationTest' })
    let serialized = ''

    editor.update(
      () => {
        $getRoot().append(
          $createParagraphNode().append($createTextNode('First paragraph')),
          $createParagraphNode().append($createTextNode('Second paragraph'))
        )
        serialized = serializeCurrentEditor().query
      },
      { discrete: true }
    )

    expect(serialized).toBe('First paragraph\nSecond paragraph')
  })
})
