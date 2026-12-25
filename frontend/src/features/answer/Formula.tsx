import { memo, useLayoutEffect, useMemo, useRef } from 'react'
import { onDemand } from './onDemand'

const useKatex = onDemand(() => import('./katex'))

interface Props {
  /** The formula as written in the answer, with its signs (`$…$`, `$$…$$`, `\(…\)`, `\[…\]`). */
  text: string
}

/**
 * A formula of an answer (FR-18, FR-20), always from left to right. As it is written until KaTeX is
 * there, and for good if KaTeX refuses it. KaTeX makes the nodes one by one, without any HTML text:
 * React only holds their place.
 */
export const Formula = memo(function Formula({ text }: Props) {
  const katex = useKatex(true)
  const drawn = useMemo(() => katex?.drawFormula(text), [katex, text])
  const place = useRef<HTMLSpanElement>(null)

  // Before the screen is painted: the formula comes at once, in place of its text.
  useLayoutEffect(() => {
    if (drawn !== undefined) place.current?.replaceChildren(drawn)
  }, [drawn])

  // Two keys: React never puts its text among the nodes of KaTeX.
  return drawn === undefined ? (
    <span key="written" dir="ltr" className="wrap-anywhere whitespace-pre-wrap">
      {text}
    </span>
  ) : (
    <span key="drawn" dir="ltr" ref={place} />
  )
})
