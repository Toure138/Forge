import type { ComponentType } from 'react'

/**
 * One component for each kind of block and each kind of text (plan P10): TypeScript refuses a kind
 * without its own. An answer is untrusted (a model's text): only React elements and text, never
 * `dangerouslySetInnerHTML`, never an `img` nor an `a`.
 */
export type Views<Node extends { type: string }> = {
  [Kind in Node['type']]: ComponentType<{ node: Extract<Node, { type: Kind }> }>
}
