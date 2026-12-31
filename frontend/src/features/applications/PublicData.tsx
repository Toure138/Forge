import {
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
  useEffect,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import {
  type PublicDataset,
  type PublicDatasetHit,
  type PublicDatasets,
  type PublicFile,
  type PublicFileChoice,
  type PublicFileProblem,
  type PublicPreview,
  getPublicDataset,
  previewPublicFile,
  searchPublicData,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatBytes, formatDate } from '../../lib/format'
import { BUTTON, FIELD, MAIN_BUTTON, QUIET_BUTTON, SMALL_BUTTON } from '../agents/styles'
import { Icon } from '../layout/Icon'
import { MoreAbout } from '../layout/MoreAbout'
import { licenseName } from './originWords'

interface Props {
  orgId: string
  /** Attaches the file to the discussion; its refusal in words, or null once it is there. */
  onTake: (choice: PublicFileChoice) => Promise<string | null>
  onClose: () => void
  /** The file is attached: the question comes next. */
  onTaken: () => void
}

const STOPS = 'button:not(:disabled), input, summary, a[href], [tabindex="0"]'
const COUNT = new Intl.NumberFormat('fr-FR')

const PROBLEMS: Readonly<Record<PublicFileProblem, string>> = {
  format: 'Format que Forge ne lit pas',
  elsewhere: 'Hébergé sur un autre site',
  too_large: 'Trop volumineux',
}

/** Something asked to the service: on its way, refused, or there. */
type Asked<Found> =
  | { status: 'asking' }
  | { status: 'refused'; message: string }
  | { status: 'found'; found: Found }

/**
 * A public file, from words to the discussion (spec 051, FR-6): the datasets, the files of one,
 * the first lines of a file, then « Utiliser ce fichier ». Over the discussion, which keeps what is
 * typed. Only the words written here leave Forge: the field never starts with anything (FR-9).
 * Everything the service says is untrusted: React text only.
 */
export function PublicData({ orgId, onTake, onClose, onTaken }: Props) {
  const box = useRef<HTMLDivElement>(null)
  const field = useRef<HTMLInputElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const isOpen = useRef(true)
  const [words, setWords] = useState('')
  const [searched, setSearched] = useState('')
  const [results, setResults] = useState<Asked<PublicDatasets> | null>(null)
  const [isAdding, setIsAdding] = useState(false)
  const [addingError, setAddingError] = useState<string | null>(null)
  const [hit, setHit] = useState<PublicDatasetHit | null>(null)
  const [dataset, setDataset] = useState<Asked<PublicDataset> | null>(null)
  const [file, setFile] = useState<PublicFile | null>(null)
  const [preview, setPreview] = useState<Asked<PublicPreview> | null>(null)
  const [isTaking, setIsTaking] = useState(false)
  const [refusal, setRefusal] = useState<string | null>(null)
  /** The last thing asked: an older answer is dropped. */
  const round = useRef(0)

  useEffect(() => {
    isOpen.current = true
    field.current?.focus()
    return () => {
      isOpen.current = false
    }
  }, [])

  // Another step: its title takes the focus, whose button is gone.
  const step = `${hit?.id ?? ''} ${file?.id ?? ''}`
  const shownStep = useRef(step)
  useEffect(() => {
    if (shownStep.current === step) return
    shownStep.current = step
    if (hit === null) field.current?.focus()
    else title.current?.focus()
  }, [step, hit])

  const ask = async <Found,>(
    call: () => Promise<Found>,
    show: (asked: Asked<Found>) => void,
  ): Promise<void> => {
    round.current += 1
    const mine = round.current
    show({ status: 'asking' })
    let asked: Asked<Found>
    try {
      asked = { status: 'found', found: await call() }
    } catch (error) {
      asked = { status: 'refused', message: errorMessage(error) }
    }
    if (isOpen.current && round.current === mine) show(asked)
  }

  const search = (query: string) => {
    setSearched(query)
    setAddingError(null)
    void ask(() => searchPublicData(orgId, query), setResults)
  }
  const onSearch = (e: FormEvent) => {
    e.preventDefault()
    const query = words.trim()
    if (query !== '') search(query)
  }
  const more = async (known: PublicDatasets) => {
    if (isAdding) return
    round.current += 1
    const mine = round.current
    setIsAdding(true)
    setAddingError(null)
    try {
      const next = await searchPublicData(orgId, searched, known.page + 1)
      if (isOpen.current && round.current === mine) {
        const seen = new Set(known.datasets.map(({ id }) => id))
        const datasets = [...known.datasets, ...next.datasets.filter(({ id }) => !seen.has(id))]
        setResults({ status: 'found', found: { ...next, datasets } })
      }
    } catch (error) {
      if (round.current === mine) setAddingError(errorMessage(error))
    }
    setIsAdding(false)
  }
  const openDataset = (one: PublicDatasetHit) => {
    setHit(one)
    void ask(() => getPublicDataset(orgId, one.id), setDataset)
  }
  const openFile = (one: PublicFile) => {
    setFile(one)
    setRefusal(null)
    void ask(() => previewPublicFile(orgId, one.id), setPreview)
  }
  const back = () => {
    round.current += 1
    setRefusal(null)
    if (file !== null) {
      setFile(null)
      setPreview(null)
    } else {
      setHit(null)
      setDataset(null)
    }
  }
  const take = async () => {
    if (isTaking || hit === null || file === null) return
    setIsTaking(true)
    setRefusal(null)
    const why = await onTake({ dataset_id: hit.id, file_id: file.id })
    if (!isOpen.current) return
    setIsTaking(false)
    if (why === null) onTaken()
    else setRefusal(why)
  }

  const onKeyDown = (e: KeyboardEvent) => {
    // The screen behind has its own keys.
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    const stops = [...(box.current?.querySelectorAll<HTMLElement>(STOPS) ?? [])]
    const at = stops.findIndex((stop) => stop === document.activeElement)
    const isLast = e.shiftKey ? at <= 0 : at === stops.length - 1
    if (!isLast) return
    e.preventDefault()
    stops.at(e.shiftKey ? -1 : 0)?.focus()
  }

  const address = dataset?.status === 'found' ? dataset.found.address : null
  return createPortal(
    <div
      className="fixed inset-0 z-40 grid place-items-center bg-black/55 split:p-6"
      onMouseDown={(e) => e.target === e.currentTarget && e.preventDefault()}
    >
      <div
        ref={box}
        role="dialog"
        aria-modal
        aria-label="Données publiques"
        tabIndex={-1}
        onKeyDown={onKeyDown}
        className="flex h-full max-h-full w-full min-w-0 flex-col overflow-hidden bg-page text-base leading-normal text-ink outline-none split:h-[80dvh] split:max-w-3xl split:rounded-lg split:border split:border-line"
      >
        <div className="flex shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-2">
          <h2 className="font-semibold">Données publiques</h2>
          <button type="button" onClick={onClose} className={BUTTON}>
            Fermer
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4">
          {hit === null ? (
            <div className="space-y-4">
              <form onSubmit={onSearch} className="space-y-2">
                <div className="flex gap-2">
                  <input
                    ref={field}
                    type="search"
                    autoComplete="off"
                    maxLength={200}
                    aria-label="Mots à chercher"
                    placeholder="population des communes"
                    value={words}
                    onChange={(e) => setWords(e.target.value)}
                    className={FIELD}
                  />
                  <button type="submit" disabled={words.trim() === ''} className={MAIN_BUTTON}>
                    Chercher
                  </button>
                </div>
                <p className="text-sm text-muted">Seuls ces mots sont envoyés à data.gouv.fr.</p>
              </form>
              {results !== null && (
                <Shown asked={results} onRetry={() => search(searched)}>
                  {(found) => (
                    <>
                      <p role="status" className="text-sm text-muted">
                        {found.datasets.length === 0
                          ? 'Aucun résultat. Essayez moins de mots, ou des mots plus courants.'
                          : `${COUNT.format(found.total)} ${found.total > 1 ? 'résultats' : 'résultat'}`}
                      </p>
                      <ul aria-label="Résultats" className="divide-y divide-line empty:hidden">
                        {found.datasets.map((one) => (
                          <li key={one.id}>
                            <button
                              type="button"
                              onClick={() => openDataset(one)}
                              className="flex min-h-14 w-full cursor-pointer items-center gap-3 rounded-lg px-2 py-2.5 text-left hover:bg-control"
                            >
                              <span className="min-w-0 flex-1 leading-snug wrap-anywhere">
                                <span className="block font-medium">{one.title}</span>
                                {one.publisher !== null && (
                                  <span className="block text-sm text-muted">{one.publisher}</span>
                                )}
                              </span>
                              <Icon name="down" className="size-4 -rotate-90 text-muted" />
                            </button>
                          </li>
                        ))}
                      </ul>
                      {addingError !== null && (
                        <p role="alert" className="text-sm text-danger">
                          {addingError}
                        </p>
                      )}
                      {found.has_more && (
                        <button
                          type="button"
                          aria-disabled={isAdding}
                          onClick={() => void more(found)}
                          className={BUTTON}
                        >
                          {isAdding ? 'Recherche…' : 'Plus de résultats'}
                        </button>
                      )}
                    </>
                  )}
                </Shown>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              <button type="button" onClick={back} className={`${QUIET_BUTTON} -ml-2`}>
                <Icon name="back" />
                {file === null ? 'Résultats' : 'Fichiers'}
              </button>
              {file === null ? (
                <>
                  <StepTitle titleRef={title} text={hit.title} detail={hit.publisher} />
                  {dataset !== null && (
                    <Shown asked={dataset} onRetry={() => openDataset(hit)}>
                      {(found) => <Dataset dataset={found} onOpen={openFile} />}
                    </Shown>
                  )}
                </>
              ) : (
                <>
                  <StepTitle titleRef={title} text={file.title} detail={sizeOf(file)} />
                  {preview?.status === 'refused' ? (
                    <p role="alert" className="text-warn">
                      Aperçu indisponible. Le fichier peut quand même être utilisé.
                    </p>
                  ) : (
                    preview !== null && (
                      <Shown asked={preview} onRetry={() => openFile(file)}>
                        {(found) => <Preview preview={found} />}
                      </Shown>
                    )
                  )}
                </>
              )}
            </div>
          )}
        </div>
        {file !== null && (
          <div className="shrink-0 space-y-2 border-t border-line px-4 py-3">
            {refusal !== null && (
              <p role="alert" className="text-sm text-pretty text-danger">
                {refusal}
              </p>
            )}
            <div className="flex flex-wrap items-center justify-end gap-3">
              {refusal !== null && <Original address={address} />}
              <p role="status" className="text-sm text-muted">
                {isTaking && 'Lecture du fichier entier…'}
              </p>
              <button
                type="button"
                aria-disabled={isTaking}
                onClick={() => void take()}
                className={`${MAIN_BUTTON} aria-disabled:opacity-60`}
              >
                {refusal === null ? 'Utiliser ce fichier' : 'Réessayer'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>,
    document.body,
  )
}

function StepTitle({
  titleRef,
  text,
  detail,
}: {
  titleRef: Ref<HTMLHeadingElement>
  text: string
  detail: string | null
}) {
  return (
    <div className="leading-snug wrap-anywhere">
      <h3 ref={titleRef} tabIndex={-1} className="text-lg font-semibold outline-none">
        {text}
      </h3>
      {detail !== null && <p className="text-sm text-muted">{detail}</p>}
    </div>
  )
}

/** On its way, refused with « Réessayer », or there. */
function Shown<Found>({
  asked,
  onRetry,
  children,
}: {
  asked: Asked<Found>
  onRetry: () => void
  children: (found: Found) => ReactNode
}) {
  switch (asked.status) {
    case 'asking':
      return (
        <p role="status" className="text-muted">
          data.gouv.fr cherche…
        </p>
      )
    case 'refused':
      return (
        <div className="space-y-3">
          <p role="alert" className="text-danger">
            {asked.message}
          </p>
          <button type="button" onClick={onRetry} className={BUTTON}>
            Réessayer
          </button>
        </div>
      )
    case 'found':
      return children(asked.found)
  }
}

function Original({ address }: { address: string | null }) {
  if (address === null) return null
  return (
    <a
      href={address}
      target="_blank"
      rel="noreferrer"
      className="inline-block py-1 text-sm underline pointer-coarse:py-3"
    >
      Voir sur data.gouv.fr
    </a>
  )
}

function sizeOf({ format, size_bytes }: PublicFile): string {
  return [format?.toUpperCase(), size_bytes === null ? null : formatBytes(size_bytes)]
    .filter((one) => one != null)
    .join(' · ')
}

/** Those that Forge reads, then the others; each group in the order of the service. */
function usableFirst(files: readonly PublicFile[]): PublicFile[] {
  return [
    ...files.filter(({ problem }) => problem === null),
    ...files.filter(({ problem }) => problem !== null),
  ]
}

function Dataset({
  dataset: { description, updated_at, license, address, files },
  onOpen,
}: {
  dataset: PublicDataset
  onOpen: (file: PublicFile) => void
}) {
  return (
    <>
      <div className="text-sm">
        {updated_at !== null && <p>{`Mis à jour le ${formatDate(updated_at)}`}</p>}
        {license !== null && <p className="wrap-anywhere">{`Licence : ${licenseName(license)}`}</p>}
        <Original address={address} />
      </div>
      {description !== '' && (
        <MoreAbout about="ces données" label="Description">
          <p className="wrap-anywhere whitespace-pre-line">{description}</p>
        </MoreAbout>
      )}
      {files.length === 0 ? (
        <p className="text-muted">Aucun fichier.</p>
      ) : (
        <ul aria-label="Fichiers" className="divide-y divide-line">
          {usableFirst(files).map((file) => (
            <li key={file.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <div className="min-w-48 flex-1 leading-snug wrap-anywhere">
                <p className="font-medium">{file.title}</p>
                <p className="text-sm text-muted">{sizeOf(file)}</p>
              </div>
              {file.problem === null ? (
                <button type="button" onClick={() => onOpen(file)} className={SMALL_BUTTON}>
                  Voir
                  <span className="sr-only"> : {file.title}</span>
                </button>
              ) : (
                <p className="text-sm text-warn">{PROBLEMS[file.problem]}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </>
  )
}

function Preview({ preview: { columns, rows, total_rows } }: { preview: PublicPreview }) {
  if (columns.length === 0) {
    return <p className="text-muted">Pas d'aperçu pour ce fichier. Il peut quand même être utilisé.</p>
  }
  return (
    <>
      {total_rows !== null && (
        <p className="text-sm text-muted">
          {`${COUNT.format(total_rows)} ${total_rows > 1 ? 'lignes' : 'ligne'}, ${COUNT.format(columns.length)} ${columns.length > 1 ? 'colonnes' : 'colonne'}`}
        </p>
      )}
      <div
        role="region"
        aria-label="Premières lignes"
        tabIndex={0}
        className="overflow-x-auto rounded-lg border border-line"
      >
        <table className="w-full text-left text-sm">
          <thead>
            <tr className="border-b border-line">
              {columns.map((column, at) => (
                <th key={at} scope="col" className="px-3 py-2 font-semibold whitespace-nowrap">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {rows.map((row, line) => (
              <tr key={line}>
                {row.map((cell, at) => (
                  <td key={at} className="max-w-72 min-w-24 px-3 py-2 align-top wrap-break-word">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  )
}
