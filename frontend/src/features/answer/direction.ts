import type { Block, Inline } from './readAnswer'

export type Direction = 'rtl' | 'ltr'

/** The scripts written from right to left. */
const RIGHT_TO_LEFT =
  /[\p{Script=Arabic}\p{Script=Hebrew}\p{Script=Syriac}\p{Script=Thaana}\p{Script=Nko}]/u

/**
 * The reading direction of a part of an answer, from its first letter (FR-6), as `dir="auto"` would
 * tell it. That attribute skips what has a direction of its own, such as each item of a list, and a
 * code must not decide for the text around it. `undefined` without any letter: the direction
 * around is kept.
 */
export function directionOf(children: readonly Inline[]): Direction | undefined {
  for (const node of children) {
    if (node.type === 'text') {
      const letter = /\p{L}/u.exec(node.text)
      if (letter !== null) return RIGHT_TO_LEFT.test(letter[0]) ? 'rtl' : 'ltr'
    } else if ('children' in node) {
      const direction = directionOf(node.children)
      if (direction !== undefined) return direction
    }
  }
  return undefined
}

/** The same for blocks inside a list or a quotation. */
export function directionOfBlocks(blocks: readonly Block[]): Direction | undefined {
  for (const block of blocks) {
    const direction = directionOfBlock(block)
    if (direction !== undefined) return direction
  }
  return undefined
}

function directionOfBlock(block: Block): Direction | undefined {
  switch (block.type) {
    case 'paragraph':
    case 'heading':
      return directionOf(block.children)
    case 'list':
      return directionOfBlocks(block.items.flatMap((item) => item.blocks))
    case 'quote':
      return directionOfBlocks(block.blocks)
    case 'table':
      return directionOf([...block.header, ...block.rows.flat()].flat())
    case 'code':
    case 'separator':
      return undefined
  }
}
