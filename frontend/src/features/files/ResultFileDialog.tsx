import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import { ApiError, type DownloadedFile, type ResultFileCheck } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON, DARK_BUTTON } from '../agents/styles'

const TITLE_MAX = 200

export interface FileChoice {
  title: string
  with_sources: boolean
}

function messageOf(error: unknown): string {
  if (!(error instanceof ApiError)) return messageFor('unknown')
  return messageFor(error.code, { purpose: 'file', slides: error.slides ?? undefined })
}

/**
 * Before the download (spec 036, FR-3, FR-12, FR-14, FR-17): the title, the sources, and the level
 * of a confidential result. A failure keeps the title, and the text stays on the screen.
 */
export function ResultFileDialog({
  heading,
  check,
  make,
  defaultTitle,
  choosesSources,
  onDone,
  onClose,
}: {
  heading: string
  check: () => Promise<ResultFileCheck>
  make: (choice: FileChoice) => Promise<DownloadedFile>
  defaultTitle: string
  choosesSources: boolean
  onDone: (file: DownloadedFile) => void
  /** Annuler or Escape. */
  onClose: () => void
}) {
  const headingId = useId()
  const titleId = useId()
  const errorId = useId()
  const box = useRef<HTMLDivElement>(null)
  const top = useRef<HTMLHeadingElement>(null)
  const [checked, setChecked] = useState<ResultFileCheck | null>(null)
  const [title, setTitle] = useState('')
  const [withSources, setWithSources] = useState(true)
  const [blank, setBlank] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const [making, setMaking] = useState(false)
  const open = useRef(true)
  const first = useRef({ check, defaultTitle })

  useEffect(() => {
    top.current?.focus()
    open.current = true
    const { check: ask, defaultTitle: proposed } = first.current
    ask().then(
      (found) => {
        if (!open.current) return
        setChecked(found)
        setTitle((found.title ?? proposed).slice(0, TITLE_MAX))
      },
      (error: unknown) => {
        if (open.current) setFailure(messageOf(error))
      },
    )
    return () => {
      open.current = false
    }
  }, [])

  // Opened under a result, it could stay hidden by the message box. Absent from jsdom.
  useEffect(() => {
    if (checked !== null) box.current?.scrollIntoView?.({ block: 'nearest' })
  }, [checked])

  const submit = async (e: FormEvent) => {
    e.preventDefault()
    if (making) return
    setBlank(title.trim() === '')
    setFailure(null)
    if (title.trim() === '') return
    setMaking(true)
    try {
      const file = await make({ title, with_sources: withSources })
      if (open.current) onDone(file)
    } catch (error) {
      if (!open.current) return
      setFailure(messageOf(error))
      setMaking(false)
    }
  }

  return (
    <div
      ref={box}
      role="dialog"
      aria-labelledby={headingId}
      onKeyDown={(e) => {
        if (e.key !== 'Escape') return
        e.stopPropagation()
        onClose()
      }}
      className="space-y-3 rounded-lg border border-line bg-page p-4"
    >
      <h3 id={headingId} ref={top} tabIndex={-1} className="font-semibold outline-none">
        {heading}
      </h3>
      <form noValidate onSubmit={(e) => void submit(e)} className="space-y-3">
        {checked !== null && (
          <>
            <div className="space-y-1">
              <label htmlFor={titleId} className="block text-sm font-medium">
                Titre
              </label>
              <input
                id={titleId}
                dir="auto"
                value={title}
                maxLength={TITLE_MAX}
                onChange={(e) => setTitle(e.target.value)}
                aria-invalid={blank}
                aria-describedby={blank ? errorId : undefined}
                className="w-full rounded-lg border border-edge bg-page px-3 py-2"
              />
              {blank && (
                <p id={errorId} role="alert" className="text-sm text-danger">
                  Donnez un titre au fichier.
                </p>
              )}
            </div>
            {choosesSources && (
              <label className="flex min-h-11 items-center gap-2">
                <input
                  type="checkbox"
                  checked={withSources}
                  onChange={(e) => setWithSources(e.target.checked)}
                  className="size-4"
                />
                Inclure les sources
              </label>
            )}
            {checked.confidential && (
              <p className="text-pretty text-warn">
                Ce résultat vient d'une base confidentielle. Chaque page portera la mention «
                Confidentiel ».
              </p>
            )}
          </>
        )}
        {failure !== null && (
          <p role="alert" className="text-pretty text-danger">
            {failure}
          </p>
        )}
        <div className="flex flex-wrap items-center gap-2">
          {checked !== null && (
            <button type="submit" aria-disabled={making} className={DARK_BUTTON}>
              Télécharger
            </button>
          )}
          <button type="button" onClick={onClose} className={BUTTON}>
            Annuler
          </button>
          <p role="status" className="text-sm text-muted">
            {making
              ? 'Préparation du fichier…'
              : checked === null && failure === null && 'Vérification du résultat…'}
          </p>
        </div>
      </form>
    </div>
  )
}
