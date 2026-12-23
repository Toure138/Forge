import type { ComponentProps, ReactNode } from 'react'

interface Props extends Omit<ComponentProps<'select'>, 'className'> {
  /** What is seen of the choice made; screen readers read the select itself. */
  face: ReactNode
  className: string
}

/**
 * A native select under a face of our own: keyboard, screen readers and the list of a phone work
 * out of the box. The select lies, invisible, over its face.
 */
export function FacedSelect({ face, className, ...select }: Props) {
  return (
    <div
      className={`relative rounded-lg has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ink ${className}`}
    >
      <div aria-hidden="true">{face}</div>
      <select
        {...select}
        className="absolute inset-0 size-full cursor-pointer bg-page text-base text-ink opacity-0 disabled:cursor-default"
      />
    </div>
  )
}
