import { useContext, useState } from 'react'
import { ApiError, type CalculationPlace, downloadWorkbook } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { BUTTON } from '../agents/styles'
import { ResultFilesAllowed } from '../files/allowed'
import { Icon } from '../layout/Icon'
import { CalculationView } from './CalculationView'
import { DOUBTFUL } from './calculationWords'
import type { OpenedCalculations } from './useCalculations'
import { saveBlob } from './useCitationViewer'

/**
 * Under the text of a Mission or of an answer (spec 048) that calculated (spec 035, FR-10, FR-13): each calculation, which
 * opens in its place, and one Excel file for those of a Mission. Nothing without any calculation.
 */
export function Calculations({ orgId, of, calculations }: {
  orgId: string
  of: CalculationPlace
  calculations: OpenedCalculations
}) {
  const { refs, opened, open, close } = calculations
  const mayDownload = useContext(ResultFilesAllowed)
  if (refs.length === 0) return null
  return (
    <section aria-label="Calculs" className="space-y-2 leading-normal">
      {refs.some(({ doubtful }) => doubtful) && (
        <p className="text-sm text-warn">{DOUBTFUL}</p>
      )}
      <ul className="space-y-2">
        {refs.map(({ n, title }) => {
          const isOpen = opened?.n === n
          return (
            <li
              key={n}
              onKeyDown={(e) => {
                if (e.key !== 'Escape' || !isOpen) return
                e.stopPropagation()
                close()
              }}
              className="rounded-lg border border-line"
            >
              <button
                type="button"
                aria-expanded={isOpen}
                onClick={() => (isOpen ? close() : open(n))}
                className="flex min-h-11 w-full cursor-pointer items-center gap-3 rounded-lg px-4 py-2 text-left hover:bg-control"
              >
                <span
                  className={`grid h-6.5 min-w-6.5 shrink-0 place-items-center rounded border px-1.5 text-sm font-semibold ${
                    isOpen ? 'border-brand bg-brand text-on-brand' : 'border-edge'
                  }`}
                >
                  {n}
                </span>{' '}
                <span className="min-w-0 flex-1 wrap-anywhere">
                  <span className="font-semibold">Calcul :</span> {title}
                </span>
                <Icon name="down" className={`size-4 shrink-0 ${isOpen ? 'rotate-180' : ''}`} />
              </button>
              {isOpen && (
                <CalculationView
                  orgId={orgId}
                  of={of}
                  n={n}
                  // Opened from the text, far above: it is shown, and read.
                  takesFocus={opened.returnTo !== undefined}
                />
              )}
            </li>
          )
        })}
      </ul>
      {mayDownload && 'missionId' in of && (
        <WorkbookButton orgId={orgId} missionId={of.missionId} />
      )}
    </section>
  )
}

function WorkbookButton({ orgId, missionId }: { orgId: string; missionId: string }) {
  const [state, setState] = useState<{ busy: boolean; code: string | null }>({
    busy: false,
    code: null,
  })
  const download = async () => {
    setState({ busy: true, code: null })
    try {
      saveBlob(await downloadWorkbook(orgId, missionId), 'calculs.xlsx')
      setState({ busy: false, code: null })
    } catch (error) {
      const code = error instanceof ApiError ? error.code : 'unknown'
      setState({ busy: false, code })
    }
  }
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      {/* `aria-disabled`: the button keeps the focus while the file is made. */}
      <button
        type="button"
        aria-disabled={state.busy}
        onClick={() => {
          if (!state.busy) void download()
        }}
        className={`${BUTTON} aria-disabled:cursor-default aria-disabled:text-muted`}
      >
        Télécharger en Excel
      </button>
      <p role="status" className="text-sm text-muted">
        {state.busy && 'Préparation du fichier…'}
      </p>
      {state.code !== null && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
    </div>
  )
}
