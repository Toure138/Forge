import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { MonthSpending, PersonSpending, SpendingOverview } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatMonth } from '../../lib/format'
import { formatRemaining, formatSpending } from '../../lib/models'
import { ROLE_LABELS } from '../../lib/roles'
import { BUTTON, DANGER_BUTTON, DARK_BUTTON, TOGGLE } from '../agents/styles'
import { MoreAbout } from '../layout/MoreAbout'
import { AMOUNT_EXPECTED, amountField, parseAmount } from './amount'
import { AmountField } from './AmountField'
import type { Outcome } from './useSpending'

interface Props {
  overview: SpendingOverview
  /** Null takes the particular limit away; 0 is a limit. */
  onSaveLimit: (userId: string, limitUsd: number | null) => Promise<Outcome>
}

type Notice = { kind: 'done' | 'failed'; text: string }

const CELL = 'py-3 align-top'
const AMOUNT_CELL = `${CELL} pl-4 text-right whitespace-nowrap tabular-nums`
/** On a wide screen, « Modifier » is at the right of the limits: they stay under one another. */
const BESIDE_BUTTON = 'split:pr-27.25'

/**
 * What each person spent, this month or the one before (FR-18): amounts only, never what they were
 * for. This month, each person also has a limit, which can be made particular (FR-4). Their names
 * are untrusted: React text only.
 */
export function PeopleSpending({ overview, onSaveLimit }: Props) {
  const titleId = useId()
  const [previous, setPrevious] = useState(false)
  const [editing, setEditing] = useState<string | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const month = previous ? overview.previous : overview.current
  // What was used is gone with its row: the focus goes to the explanation.
  const failed = useRef<HTMLParagraphElement>(null)
  useEffect(() => failed.current?.focus(), [notice])

  const save = async (person: PersonSpending, limitUsd: number | null): Promise<Outcome> => {
    const code = await onSaveLimit(person.user_id, limitUsd)
    if (code === null) {
      const text =
        limitUsd === null
          ? `La limite particulière de ${person.name} est retirée : celle de son rôle s'applique.`
          : `La limite de ${person.name} est enregistrée.`
      setNotice({ kind: 'done', text })
    } else if (code === 'not_found') {
      // Their row is gone with what was typed: the explanation takes its place.
      setNotice({ kind: 'failed', text: `${person.name} ne fait plus partie de l'organisation.` })
      setEditing(null)
    }
    return code
  }

  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Dépense par personne
      </h2>
      <div
        role="group"
        aria-label="Mois affiché"
        className="mt-1.5 flex flex-wrap gap-x-6 border-b border-line"
      >
        {[overview.current, overview.previous].map(({ month: day }, i) => (
          <button
            key={day}
            type="button"
            aria-pressed={previous === (i === 1)}
            onClick={() => {
              setPrevious(i === 1)
              setEditing(null)
              setNotice(null)
            }}
            className={TOGGLE}
          >
            {formatMonth(day)}
          </button>
        ))}
      </div>
      <p role="status" className="text-sm wrap-anywhere text-muted not-empty:mt-3">
        {notice?.kind === 'done' && notice.text}
      </p>
      {notice?.kind === 'failed' && (
        <p ref={failed} role="alert" tabIndex={-1} className="mt-3 wrap-anywhere text-danger">
          {notice.text}
        </p>
      )}
      <table aria-labelledby={titleId} className="mt-1 w-full text-left">
        <thead className="border-b border-line text-sm text-muted">
          <tr>
            <th scope="col" className="py-2.5 font-normal">
              Personne
            </th>
            <th scope="col" className="py-2.5 pl-4 text-right font-normal">
              Dépense
            </th>
            {!previous && (
              <th scope="col" className={`py-2.5 pl-4 text-right font-normal ${BESIDE_BUTTON}`}>
                Limite
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {month.people.map((person) => (
            <PersonRows
              key={person.user_id}
              person={person}
              capUsd={overview.organization_cap_usd}
              editing={editing === person.user_id}
              onEdit={(open) => {
                setEditing(open ? person.user_id : null)
                if (open) setNotice(null)
              }}
              onSave={(limitUsd) => save(person, limitUsd)}
            />
          ))}
          {month.departed_usd > 0 && (
            <tr className="border-b border-line">
              <th scope="row" className={`${CELL} font-normal`}>
                Personnes parties
              </th>
              <td className={AMOUNT_CELL}>{formatSpending(month.departed_usd)}</td>
              {!previous && <td />}
            </tr>
          )}
        </tbody>
        <Total month={month} limitUsd={previous ? null : appliedLimit(overview)} />
      </table>
      <MoreAbout about="le calcul des montants">
        <p>
          Ce qui est mis de côté pour les réponses en cours et pour les workflows en attente est
          compris. Chaque montant est arrondi au centime supérieur : le total peut différer de quelques
          centimes de la somme des lignes.
        </p>
      </MoreAbout>
    </section>
  )
}

/** The lower of the two applies, when the operator lowered the cap. */
function appliedLimit({ limits, organization_cap_usd: cap }: SpendingOverview): number {
  return Math.min(limits.organization_limit_usd, cap)
}

function Total({ month, limitUsd }: { month: MonthSpending; limitUsd: number | null }) {
  return (
    <tfoot>
      <tr className="font-semibold">
        <th scope="row" className={CELL}>
          Total
        </th>
        <td className={AMOUNT_CELL}>{formatSpending(month.total_usd)}</td>
        {limitUsd !== null && (
          <td className={`${AMOUNT_CELL} ${BESIDE_BUTTON}`}>{formatRemaining(limitUsd)}</td>
        )}
      </tr>
    </tfoot>
  )
}

interface RowProps {
  person: PersonSpending
  capUsd: number
  editing: boolean
  onEdit: (open: boolean) => void
  onSave: (limitUsd: number | null) => Promise<Outcome>
}

function PersonRows({ person, capUsd, editing, onEdit, onSave }: RowProps) {
  const { name, role, spent_usd: spent, limit } = person
  const editorId = useId()
  const button = useRef<HTMLButtonElement>(null)
  const close = () => {
    onEdit(false)
    button.current?.focus()
  }

  return (
    <>
      <tr className={editing ? '' : 'border-b border-line'}>
        <th scope="row" className={`${CELL} font-normal`}>
          <span className="font-medium wrap-anywhere">{name}</span>{' '}
          <span className="block text-sm text-muted">{ROLE_LABELS[role]}</span>
        </th>
        <td className={AMOUNT_CELL}>{formatSpending(spent)}</td>
        {limit !== null && (
          <td className={AMOUNT_CELL}>
            <div className="flex flex-col items-end gap-x-4 gap-y-1.5 split:flex-row split:items-start split:justify-end">
              <span>
                {formatRemaining(limit.limit_usd)}{' '}
                {limit.particular && (
                  <span className="block text-sm text-muted">particulière</span>
                )}
              </span>{' '}
              <button
                ref={button}
                type="button"
                aria-label={`Modifier la limite de ${name}`}
                aria-expanded={editing}
                aria-controls={editing ? editorId : undefined}
                onClick={() => (editing ? close() : onEdit(true))}
                className={`${BUTTON} split:-my-1.5`}
              >
                Modifier
              </button>
            </div>
          </td>
        )}
      </tr>
      {editing && limit !== null && (
        <tr className="border-b border-line">
          <td id={editorId} colSpan={3} className="pb-4">
            <LimitEditor
              name={name}
              limit={limit}
              capUsd={capUsd}
              onSave={async (limitUsd) => {
                const code = await onSave(limitUsd)
                if (code === null) close()
                return code
              }}
              onCancel={close}
            />
          </td>
        </tr>
      )}
    </>
  )
}

function LimitEditor({
  name,
  limit,
  capUsd,
  onSave,
  onCancel,
}: {
  name: string
  limit: NonNullable<PersonSpending['limit']>
  capUsd: number
  onSave: (limitUsd: number | null) => Promise<Outcome>
  onCancel: () => void
}) {
  const [text, setText] = useState(() => amountField(limit.limit_usd))
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const input = useRef<HTMLInputElement>(null)
  useEffect(() => {
    input.current?.focus()
    input.current?.select()
  }, [])

  const save = async (limitUsd: number | null) => {
    if (saving) return
    setError(null)
    setSaving(true)
    const code = await onSave(limitUsd)
    setSaving(false)
    if (code === null) return
    setError(code)
    input.current?.focus()
  }
  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    const amount = parseAmount(text)
    if (amount !== null) return void save(amount)
    setError('invalid')
    input.current?.focus()
  }
  const message =
    error === null
      ? null
      : error === 'invalid'
        ? AMOUNT_EXPECTED
        : messageFor(error, { platformCapUsd: capUsd })

  return (
    <form
      noValidate
      onSubmit={onSubmit}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onCancel()
      }}
      className="rounded-lg border border-edge p-4 whitespace-normal"
    >
      <AmountField
        label={`Limite particulière de ${name}`}
        hint={`Elle remplace celle de son rôle, sans dépasser ${formatSpending(capUsd)}. 0 ne laisse que les modèles gratuits.`}
        error={message}
        alert
        value={text}
        onChange={setText}
        inputRef={input}
      />
      <div className="mt-4 flex flex-wrap gap-2">
        <button type="submit" aria-disabled={saving} className={DARK_BUTTON}>
          Enregistrer
        </button>
        {limit.particular && (
          <button
            type="button"
            aria-disabled={saving}
            onClick={() => void save(null)}
            className={DANGER_BUTTON}
          >
            Retirer cette limite
          </button>
        )}
        <button type="button" onClick={onCancel} className={BUTTON}>
          Annuler
        </button>
      </div>
    </form>
  )
}
