import type { ReactNode } from 'react'

interface Props {
  /** Of what, for a screen reader: several may be on the same page. */
  about: string
  label?: string
  children: ReactNode
}

/**
 * An explanation that nobody needs to go on, closed at first: the screens show no help text by
 * themselves. What has a consequence (a cost, a deletion, a refusal) stays in sight, never here.
 */
export function MoreAbout({ about, label = 'En savoir plus', children }: Props) {
  return (
    <details className="w-fit max-w-[68ch] text-sm text-pretty text-muted">
      <summary className="relative cursor-pointer py-1 underline pointer-coarse:py-3">
        {label}
        <span className="sr-only"> : {about}</span>
      </summary>
      <div className="space-y-1.5 pt-1">{children}</div>
    </details>
  )
}
