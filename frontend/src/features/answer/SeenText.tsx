import { hiddenMadeVisible } from './invisible'

/** An untrusted text, its hidden characters shown by their number. */
export function SeenText({ text }: { text: string }) {
  return hiddenMadeVisible(text).map((piece, i) =>
    piece.hidden ? (
      <span key={i} className="rounded-sm border border-warn px-0.5 text-xs text-warn">
        {piece.text}
      </span>
    ) : (
      piece.text
    ),
  )
}
