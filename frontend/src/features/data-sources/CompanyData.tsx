import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import {
  type DataChoice,
  type DataPreview,
  type DataSourceView,
  type DataTable,
  listDataSources,
  previewData,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'
import { type Asked, FirstRows, PickDialog, Shown, StepTitle } from '../applications/PickDialog'
import { BUTTON, MAIN_BUTTON, QUIET_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { ChoicesForm } from './ChoicesForm'
import { type Choices, requestOf, startOf } from './requests'

const COUNT = new Intl.NumberFormat('fr-FR')
const FORM = 'company-data-choices'

interface Props {
  orgId: string
  /** From « Applications »: only this one. */
  sourceId?: string
  /** Attaches the data to the discussion; the refusal in words, or null once they are there. */
  onTake: (choice: DataChoice) => Promise<string | null>
  onClose: () => void
  onTaken: () => void
}
interface Place {
  source: DataSourceView
  table: DataTable
}

/**
 * Data of a database of the organization, from a table to the discussion (spec 052, FR-9 to FR-11):
 * a table, a period and filters, all the rows or a summary, the first lines, then « Utiliser ces
 * données ». Nobody writes a query. All that the database says is untrusted: React text only.
 */
export function CompanyData({ orgId, sourceId, onTake, onClose, onTaken }: Props) {
  const title = useRef<HTMLHeadingElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const result = useRef<HTMLDivElement>(null)
  const isOpen = useRef(true)
  /** The last thing asked: an older answer is dropped. */
  const round = useRef(0)
  const [sources, setSources] = useState<Asked<DataSourceView[]>>({ status: 'asking' })
  const [asks, setAsks] = useState(0)
  const [place, setPlace] = useState<Place | null>(null)
  const [choices, setChoices] = useState<Choices | null>(null)
  const [preview, setPreview] = useState<Asked<DataPreview> | null>(null)
  /** The rows shown first, whose values the filters offer. */
  const [sample, setSample] = useState<DataPreview | null>(null)
  const [isTaking, setIsTaking] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)

  useEffect(() => {
    isOpen.current = true
    list.current?.focus()
    return () => {
      isOpen.current = false
    }
  }, [])
  useEffect(() => {
    let isCurrent = true
    listDataSources(orgId).then(
      (found) => {
        const shown = found.filter(
          ({ id, tables }) => tables.length > 0 && (sourceId === undefined || id === sourceId),
        )
        if (isCurrent) setSources({ status: 'found', found: shown })
      },
      (error: unknown) =>
        isCurrent && setSources({ status: 'refused', message: errorMessage(error) }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, sourceId, asks])

  const look = useCallback(
    async ({ source, table }: Place, wanted: Choices) => {
      round.current += 1
      const mine = round.current
      setPreview({ status: 'asking' })
      setRefusal(null)
      let asked: Asked<DataPreview>
      try {
        const request = requestOf(table.id, wanted, new Date())
        asked = { status: 'found', found: await previewData(orgId, { source_id: source.id, ...request }) }
      } catch (error) {
        asked = { status: 'refused', message: errorMessage(error) }
      }
      if (!isOpen.current || round.current !== mine) return
      setPreview(asked)
      if (asked.status === 'found' && !wanted.isSummary) {
        const { found } = asked
        setSample((known) => known ?? found)
      }
    },
    [orgId],
  )

  const shownId = place?.table.id ?? null
  const before = useRef(shownId)
  useEffect(() => {
    if (before.current === shownId) return
    before.current = shownId
    if (shownId === null) list.current?.focus()
    else title.current?.focus()
  }, [shownId])

  const open = (next: Place) => {
    const start = startOf(next.table.columns)
    setPlace(next)
    setChoices(start)
    void look(next, start)
  }
  const back = () => {
    round.current += 1
    setSample(null)
    setPlace(null)
    setChoices(null)
    setPreview(null)
    setRefusal(null)
  }
  const change = (next: Choices) => {
    round.current += 1
    setChoices(next)
    setPreview(null) // it no longer shows what would be taken
    setRefusal(null)
  }
  const onLook = (e: FormEvent) => {
    e.preventDefault()
    if (place === null || choices === null) return
    void look(place, choices).then(() => {
      // On a phone, it comes under the choices.
      requestAnimationFrame(() => result.current?.scrollIntoView?.({ block: 'nearest' }))
    })
  }
  const take = async () => {
    if (isTaking || place === null || choices === null) return
    const form = document.getElementById(FORM)
    if (form instanceof HTMLFormElement && !form.reportValidity()) return
    setIsTaking(true)
    setRefusal(null)
    const request = requestOf(place.table.id, choices, new Date())
    const why = await onTake({ source_id: place.source.id, ...request })
    if (!isOpen.current) return
    setIsTaking(false)
    if (why === null) onTaken()
    else setRefusal(why)
  }

  const found = preview?.status === 'found' ? preview.found : null
  const nothing = found !== null && found.total_rows === 0
  const tooMany = found !== null && found.total_rows === null
  return (
    <PickDialog
      label="Données de l'entreprise"
      onClose={onClose}
      footer={
        place !== null && (
          <>
            {refusal !== null && (
              <p role="alert" className="text-sm text-pretty text-danger">
                {refusal}
              </p>
            )}
            <div className="flex flex-wrap items-center justify-end gap-3">
              <p role="status" className="text-sm text-muted">
                {isTaking && 'Lecture des données…'}
              </p>
              <button type="submit" form={FORM} className={BUTTON}>
                Voir
              </button>
              <button
                type="button"
                disabled={nothing || tooMany}
                aria-disabled={isTaking}
                onClick={() => void take()}
                className={`${MAIN_BUTTON} aria-disabled:opacity-60`}
              >
                {refusal === null ? 'Utiliser ces données' : 'Réessayer'}
              </button>
            </div>
          </>
        )
      }
    >
      {place === null || choices === null ? (
        <div ref={list} tabIndex={-1} className="outline-none">
          <Shown
            asked={sources}
            waiting="Chargement…"
            onRetry={() => {
              setSources({ status: 'asking' })
              setAsks((n) => n + 1)
            }}
          >
            {(shown) => <Tables sources={shown} onOpen={open} />}
          </Shown>
        </div>
      ) : (
        <div className="space-y-4">
          <button type="button" onClick={back} className={`${QUIET_BUTTON} -ml-2`}>
            <Icon name="back" />
            Tables
          </button>
          <StepTitle
            titleRef={title}
            text={place.table.label}
            detail={`${place.source.name} · ${LEVEL_LABELS[place.source.level]}`}
          />
          <form id={FORM} onSubmit={onLook}>
            <ChoicesForm
              columns={place.table.columns}
              sample={sample}
              choices={choices}
              onChange={change}
            />
          </form>
          {preview !== null && (
            <Shown
              asked={preview}
              waiting="Lecture des données…"
              onRetry={() => void look(place, choices)}
            >
              {(data) => (
                <div ref={result}>
                  <Result preview={data} isSummary={choices.isSummary} />
                </div>
              )}
            </Shown>
          )}
        </div>
      )}
    </PickDialog>
  )
}

function Tables({
  sources,
  onOpen,
}: {
  sources: readonly DataSourceView[]
  onOpen: (place: Place) => void
}) {
  if (sources.length === 0) {
    return <p className="text-muted">Aucune base ne vous est ouverte.</p>
  }
  return (
    <div className="space-y-5">
      {sources.map((source) => (
        <section key={source.id} aria-label={source.name}>
          <h3 className="px-2 text-sm font-semibold text-muted wrap-anywhere">
            {`${source.name} · ${LEVEL_LABELS[source.level]}`}
          </h3>
          <ul className="divide-y divide-line">
            {source.tables.map((table) => (
              <li key={table.id}>
                <button
                  type="button"
                  onClick={() => onOpen({ source, table })}
                  className="flex min-h-14 w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-2.5 text-left hover:bg-control"
                >
                  <Icon name="data" className="size-5 text-muted" />
                  <span className="min-w-0 flex-1 font-medium wrap-anywhere">{table.label}</span>
                  <Icon name="down" className="size-4 -rotate-90 text-muted" />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  )
}

function Result({
  preview: { columns, rows, total_rows, max_rows },
  isSummary,
}: {
  preview: DataPreview
  isSummary: boolean
}) {
  if (total_rows === 0) {
    return (
      <p role="status" className="text-muted">
        Aucune ligne ne correspond.
      </p>
    )
  }
  return (
    <div className="space-y-2">
      {total_rows === null ? (
        <p role="alert" className="text-sm text-warn">
          {`Plus de ${COUNT.format(max_rows)} lignes. Ajoutez un filtre${isSummary ? '' : ', ou choisissez « Résumé »'}.`}
        </p>
      ) : (
        <p role="status" className="text-sm text-muted">
          {`${COUNT.format(total_rows)} ${total_rows > 1 ? 'lignes' : 'ligne'}`}
          {rows.length < total_rows && `, dont ${rows.length} affichées`}
        </p>
      )}
      <FirstRows columns={columns} rows={rows} />
    </div>
  )
}
