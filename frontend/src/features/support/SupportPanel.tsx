import {
  type FormEvent,
  type KeyboardEvent,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from 'react'
import { createPortal } from 'react-dom'
import {
  type SupportHours,
  type SupportRequest,
  type SupportSheet,
  type SupportSheetPart,
  askForSupport,
  listMySupportRequests,
  readSupportSheet,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatDate } from '../../lib/format'
import { BUTTON, FIELD, FIELD_LABEL, MAIN_BUTTON, TOGGLE } from '../agents/styles'
import { SupportSheetView } from './SupportSheetView'
import { HOURS, SHEET_PART_LABELS, hoursLabel, statusLabel } from './supportWords'

const REASON_MIN = 10
const REASON_MAX = 300
const PARTS = Object.keys(SHEET_PART_LABELS) as SupportSheetPart[]
const FOCUSABLE = 'button:not([disabled]), input, textarea, [tabindex="0"]'

/**
 * The window of an operator of the platform (spec 031): ask an organization for an access, then
 * read its sheet. Over the whole screen, whether or not they belong to an organization.
 */
export function SupportPanel({ onClose }: { onClose: () => void }) {
  const [requests, setRequests] = useState<SupportRequest[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [opened, setOpened] = useState<string | null>(null)
  const panel = useRef<HTMLDivElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  const read = useCallback(
    () =>
      listMySupportRequests().then(
        (mine) => {
          setRequests(mine)
          setError(null)
        },
        (err: unknown) => setError(errorMessage(err)),
      ),
    [],
  )
  useEffect(() => {
    void read()
    const opener = document.activeElement
    heading.current?.focus()
    return () => {
      if (opener instanceof HTMLElement) opener.focus()
    }
  }, [read])

  /** The screen behind has its own keys, and Tab does not go there. */
  const onKeyDown = (e: KeyboardEvent) => {
    e.stopPropagation()
    if (e.key === 'Escape') onClose()
    if (e.key !== 'Tab') return
    const all = [...(panel.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])]
    const [first, last] = [all[0], all[all.length - 1]]
    const at = document.activeElement
    if (e.shiftKey ? at === first || at === heading.current : at === last) {
      e.preventDefault()
      ;(e.shiftKey ? last : first).focus()
    }
  }

  return createPortal(
    <div
      ref={panel}
      role="dialog"
      aria-modal
      aria-label="Support"
      onKeyDown={onKeyDown}
      className="fixed inset-0 z-40 flex flex-col bg-page text-base leading-normal text-ink"
    >
      <div className="flex min-h-19 shrink-0 items-center justify-between gap-3 border-b border-line px-4 py-3 split:px-7">
        <h2
          ref={heading}
          tabIndex={-1}
          className="text-xl leading-tight font-bold outline-none"
        >
          Support
        </h2>
        <button type="button" onClick={onClose} className={BUTTON}>
          Fermer
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-4 split:p-7">
        <div className="mx-auto max-w-2xl space-y-8">
          <AskForm onAsked={() => void read()} />
          <section className="space-y-2">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold">Mes demandes</h3>
              <button type="button" onClick={() => void read()} className={BUTTON}>
                Actualiser
              </button>
            </div>
            {error !== null && (
              <p role="alert" className="text-sm text-danger">
                {error}
              </p>
            )}
            {requests?.length === 0 && <p className="text-muted">Aucune demande</p>}
            {requests !== null && requests.length > 0 && (
              <ul className="divide-y divide-line">
                {requests.map((request) => (
                  <li key={request.id} className="space-y-2 py-3 text-sm">
                    <p className="font-medium whitespace-pre-wrap wrap-anywhere">
                      {request.reason}
                    </p>
                    <p className="text-muted">
                      {hoursLabel(request.hours)}, demandé le {formatDate(request.created_at)}
                      <br />
                      {statusLabel(request)}
                    </p>
                    {(request.status === 'open' || opened === request.id) && (
                      <button
                        type="button"
                        aria-expanded={opened === request.id}
                        aria-label={`${opened === request.id ? 'Fermer' : 'Ouvrir'} la fiche : ${request.reason}`}
                        onClick={() => setOpened(opened === request.id ? null : request.id)}
                        className={BUTTON}
                      >
                        {opened === request.id ? 'Fermer la fiche' : 'Ouvrir la fiche'}
                      </button>
                    )}
                    {opened === request.id && (
                      <Sheet requestId={request.id} onRefused={() => void read()} />
                    )}
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      </div>
    </div>,
    document.body,
  )
}

function AskForm({ onAsked }: { onAsked: () => void }) {
  const [code, setCode] = useState('')
  const [reason, setReason] = useState('')
  const [hours, setHours] = useState<SupportHours>(24)
  const [error, setError] = useState<string | null>(null)
  const [isSent, setSent] = useState(false)
  const busy = useRef(false)
  const codeField = useRef<HTMLInputElement>(null)
  const id = useId()

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (busy.current) return
    setSent(false)
    if (code.trim() === '') return setError('Saisissez le code de support.')
    if (reason.trim().length < REASON_MIN) {
      return setError(`Donnez un motif d'au moins ${REASON_MIN} caractères.`)
    }
    busy.current = true
    setError(null)
    try {
      await askForSupport(code.trim(), reason.trim(), hours)
      setSent(true)
      setCode('')
      setReason('')
      codeField.current?.focus()
      onAsked()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      busy.current = false
    }
  }

  return (
    <form noValidate onSubmit={(e) => void onSubmit(e)} className="space-y-3">
      <h3 className="font-semibold">Demander un accès</h3>
      <div>
        <label htmlFor={`${id}-code`} className={FIELD_LABEL}>
          Code de support
        </label>
        <input
          ref={codeField}
          id={`${id}-code`}
          value={code}
          maxLength={64}
          autoComplete="off"
          spellCheck={false}
          onChange={(e) => setCode(e.target.value)}
          className={FIELD}
        />
      </div>
      <div>
        <label htmlFor={`${id}-reason`} className={FIELD_LABEL}>
          Motif
        </label>
        <textarea
          id={`${id}-reason`}
          value={reason}
          rows={3}
          maxLength={REASON_MAX}
          onChange={(e) => setReason(e.target.value)}
          className={FIELD}
        />
      </div>
      <fieldset>
        <legend className="mb-1.5 font-semibold">Durée</legend>
        <div className="flex flex-wrap gap-x-5">
          {HOURS.map((value) => (
            <label key={value} className="flex min-h-11 items-center gap-2">
              <input
                type="radio"
                name={`${id}-hours`}
                checked={hours === value}
                onChange={() => setHours(value)}
              />
              {hoursLabel(value)}
            </label>
          ))}
        </div>
      </fieldset>
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
      <p role="status" className="text-sm text-ok empty:hidden">
        {isSent && 'Demande envoyée si ce code est valide.'}
      </p>
      <button type="submit" className={MAIN_BUTTON}>
        Demander
      </button>
    </form>
  )
}

/** Only the part that is asked is read: each reading is told to the organization. */
function Sheet({ requestId, onRefused }: { requestId: string; onRefused: () => void }) {
  const [part, setPart] = useState<SupportSheetPart | null>(null)
  const [sheet, setSheet] = useState<SupportSheet | null>(null)
  const [error, setError] = useState<string | null>(null)
  const asked = useRef(0)

  const read = async (next: SupportSheetPart) => {
    const mine = ++asked.current
    setPart(next)
    setSheet(null)
    setError(null)
    try {
      const answer = await readSupportSheet(requestId, next)
      if (mine === asked.current) setSheet(answer)
    } catch (err) {
      if (mine !== asked.current) return
      setPart(null)
      setError(errorMessage(err))
      onRefused()
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-line p-4">
      <div role="group" aria-label="Parties de la fiche" className="flex flex-wrap gap-x-4">
        {PARTS.map((name) => (
          <button
            key={name}
            type="button"
            aria-pressed={part === name}
            onClick={() => void read(name)}
            className={TOGGLE}
          >
            {SHEET_PART_LABELS[name]}
          </button>
        ))}
      </div>
      {error !== null && (
        <p role="alert" className="text-danger">
          {error}
        </p>
      )}
      <div role="region" aria-live="polite" aria-label="Contenu de la fiche">
        {part !== null && sheet === null && <p className="text-muted">Chargement…</p>}
        {sheet !== null && <SupportSheetView sheet={sheet} />}
      </div>
    </div>
  )
}
