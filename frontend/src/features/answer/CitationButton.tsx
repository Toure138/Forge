interface Props {
  /** The number of a source verified by the server. */
  n: number
  /** Whether this source is the one opened now. */
  opened: boolean
  /** `marker`: this button, which gets the focus back when the source closes. */
  onCite: (n: number, marker: HTMLButtonElement) => void
}

/** The number of a source, in an answer or in a cited passage: the only thing that opens it. */
export function CitationButton({ n, opened, onCite }: Props) {
  return (
    <button
      type="button"
      aria-label={`Ouvrir la citation ${n}`}
      onClick={(e) => onCite(n, e.currentTarget)}
      className={`relative mx-0.5 inline-flex h-6.5 min-w-6.5 cursor-pointer items-center justify-center rounded border px-1.5 align-[1px] text-sm leading-none font-semibold ${
        opened ? 'border-brand bg-brand text-on-brand' : 'border-edge hover:ring-1 hover:ring-ink'
      }`}
    >
      {/* The brackets stay in the text, for whoever copies the answer. */}
      <span className="sr-only">[</span>
      {n}
      <span className="sr-only">]</span>
    </button>
  )
}
