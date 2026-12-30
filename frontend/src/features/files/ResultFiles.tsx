import { useContext, useEffect, useRef, useState } from 'react'
import type { DownloadedFile, ResultFileCheck, ResultFileFormat } from '../../lib/api'
import { BUTTON } from '../agents/styles'
import { saveBlob } from '../chat/useCitationViewer'
import { type FileChoice, ResultFileDialog } from './ResultFileDialog'
import { ResultFilesAllowed } from './allowed'

const BUTTON_NAMES: Readonly<Record<ResultFileFormat, string>> = {
  word: 'Télécharger en Word',
  slides: 'Télécharger en PowerPoint',
}

interface Props {
  /** Asks what the window shows first: it can fail with the reason of the server. */
  check: () => Promise<ResultFileCheck>
  make: (format: ResultFileFormat, choice: FileChoice) => Promise<DownloadedFile>
  /** The title proposed when the server proposes none. */
  defaultTitle?: string
  hasSources: boolean
  /** The result is a presentation (FR-4). */
  slides?: boolean
}

/**
 * Under a result: the files made from it (spec 036, FR-1, FR-4). Nothing for a Guest, nor when the
 * organization stopped them (FR-15). The interface hides; the server decides.
 */
export function ResultFiles({ check, make, defaultTitle = '', hasSources, slides = false }: Props) {
  const allowed = useContext(ResultFilesAllowed)
  const [format, setFormat] = useState<ResultFileFormat | null>(null)
  const [done, setDone] = useState(false)
  const buttons = useRef(new Map<ResultFileFormat, HTMLButtonElement>())
  /** The button that opened the window: the focus goes back to it. */
  const opener = useRef<ResultFileFormat | null>(null)

  useEffect(() => {
    if (format !== null || opener.current === null) return
    buttons.current.get(opener.current)?.focus()
    opener.current = null
  }, [format])

  if (!allowed) return null
  const formats: ResultFileFormat[] = slides ? ['word', 'slides'] : ['word']
  return (
    <div className="space-y-3 leading-normal">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        {formats.map((one) => (
          <button
            key={one}
            ref={(element) => {
              if (element === null) buttons.current.delete(one)
              else buttons.current.set(one, element)
            }}
            type="button"
            aria-expanded={format === one}
            onClick={() => {
              setDone(false)
              opener.current = one
              setFormat(one)
            }}
            className={BUTTON}
          >
            {BUTTON_NAMES[one]}
          </button>
        ))}
        <p role="status" className="text-sm text-muted">
          {done && 'Fichier téléchargé.'}
        </p>
      </div>
      {format !== null && (
        <ResultFileDialog
          key={format}
          heading={BUTTON_NAMES[format]}
          check={check}
          make={(choice) => make(format, choice)}
          defaultTitle={defaultTitle}
          // The sources of a presentation always stay (FR-6).
          choosesSources={hasSources && format === 'word'}
          onDone={({ blob, name }) => {
            saveBlob(blob, name)
            setDone(true)
            setFormat(null)
          }}
          onClose={() => setFormat(null)}
        />
      )}
    </div>
  )
}
