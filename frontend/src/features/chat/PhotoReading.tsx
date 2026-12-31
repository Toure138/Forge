import { useEffect, useRef, useState } from 'react'
import { type AttachmentLevel, type PhotoOffer, getPhotoOffer, readPhoto } from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { BUTTON, MAIN_BUTTON } from '../agents/styles'
import { type CheckedTable, csvOf, toCheck } from './photoTable'
import { PhotoTableDialog } from './PhotoTableDialog'

interface Props {
  orgId: string
  file: File
  level: AttachmentLevel
  /** The table that the person checked, to attach in place of the photo. */
  onTable: (table: File) => void
  onReadLong: () => void
}

/**
 * A photo that was chosen (spec 048, FR-9 to FR-12): who would read it and the most it can cost,
 * then its table to check. Nothing leaves before « Lire la photo ».
 */
export function PhotoReading({ orgId, file, level, onTable, onReadLong }: Props) {
  const [offer, setOffer] = useState<PhotoOffer | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [isReading, setIsReading] = useState(false)
  const [table, setTable] = useState<CheckedTable | null>(null)
  const [isOpen, setIsOpen] = useState(false)
  const running = useRef<AbortController | null>(null)
  const button = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    let active = true
    getPhotoOffer(orgId, level)
      .then((found) => active && setOffer(found))
      .catch((failed: unknown) => active && setError(errorMessage(failed)))
    return () => {
      active = false
    }
  }, [orgId, level])
  useEffect(() => () => running.current?.abort(), [])

  const read = async () => {
    if (running.current !== null) return
    const abort = new AbortController()
    running.current = abort
    setIsReading(true)
    setError(null)
    try {
      const found = await readPhoto(orgId, file, level, abort.signal)
      if (abort.signal.aborted) return
      setTable(toCheck(found))
      setIsOpen(true)
    } catch (failed) {
      if (abort.signal.aborted) return
      setError(errorMessage(failed))
    }
    running.current = null
    setIsReading(false)
  }

  const close = () => {
    setIsOpen(false)
    requestAnimationFrame(() => button.current?.focus())
  }

  return (
    <div className="space-y-2">
      {error !== null && (
        <p role="alert" className="text-sm text-pretty text-danger">
          {error}
        </p>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {table !== null ? (
          <button ref={button} type="button" onClick={() => setIsOpen(true)} className={MAIN_BUTTON}>
            Vérifier le tableau
          </button>
        ) : (
          offer !== null && (
            <button
              type="button"
              aria-disabled={isReading}
              onClick={() => void read()}
              className={MAIN_BUTTON}
            >
              {isReading ? 'Lecture de la photo…' : 'Lire la photo'}
            </button>
          )
        )}
        {table === null && !isReading && (
          <button type="button" onClick={onReadLong} className={BUTTON}>
            Lancer la lecture longue
          </button>
        )}
        {offer !== null && table === null && (
          <span className="text-sm text-muted">
            {`${offer.model.display_name} · ${formatSpending(offer.max_cost_usd)} au plus`}
          </span>
        )}
      </div>
      {isOpen && table !== null && (
        <PhotoTableDialog
          photo={file}
          table={table}
          onChange={setTable}
          onClose={close}
          onUse={() => {
            setIsOpen(false)
            onTable(csvOf(table, file.name))
          }}
        />
      )}
    </div>
  )
}
