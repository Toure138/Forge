interface Props {
  /** Untrusted: plain text only. */
  name: string
  /** Under the name: its pages, or what happens to a document taken away. */
  note: string
  warn?: boolean
  kept: boolean
  onToggle: (keep: boolean) => void
}

/** A document that waits for an agreement, and can be taken away (specs 012 and 018). */
export function DocumentChoice({ name, note, warn = false, kept, onToggle }: Props) {
  return (
    <li className="border-b border-line">
      <label className="flex min-h-13 cursor-pointer items-center gap-3 py-2 has-disabled:cursor-default">
        <input
          type="checkbox"
          className="size-5 shrink-0 accent-brand"
          checked={kept}
          onChange={(e) => onToggle(e.target.checked)}
        />
        <span className="min-w-0 leading-snug">
          <span className={`wrap-anywhere ${kept ? '' : 'text-muted line-through'}`}>{name}</span>{' '}
          <span className={`block text-sm ${warn ? 'text-warn' : 'text-muted'}`}>{note}</span>
        </span>
      </label>
    </li>
  )
}
