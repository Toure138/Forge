import { TOGGLE } from '../agents/styles'

interface Props<T extends string> {
  /** Of the group, for a screen reader. */
  label: string
  views: readonly { id: T; label: string }[]
  shown: T
  onShow: (view: T) => void
}

/** The few views of a screen (spec 046, P3): one is shown, the others are one press away. */
export function Views<T extends string>({ label, views, shown, onShow }: Props<T>) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-x-3 border-b border-line split:gap-x-5">
      {views.map((view) => (
        <button
          key={view.id}
          type="button"
          aria-pressed={view.id === shown}
          onClick={() => onShow(view.id)}
          className={`${TOGGLE} -mb-px`}
        >
          {view.label}
        </button>
      ))}
    </div>
  )
}
