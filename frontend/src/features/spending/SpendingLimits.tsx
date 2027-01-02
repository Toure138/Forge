import { type FormEvent, useEffect, useId, useRef, useState } from 'react'
import type { SpendingLimits as Limits } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { formatSpending } from '../../lib/models'
import { MAIN_BUTTON } from '../agents/styles'
import { MoreAbout } from '../layout/MoreAbout'
import { AMOUNT_EXPECTED, amountField, parseAmount } from './amount'
import { AmountField } from './AmountField'
import type { Outcome } from './useSpending'

type Key = keyof Limits

const FIELDS: readonly { key: Key; label: string }[] = [
  { key: 'organization_limit_usd', label: "Toute l'organisation" },
  { key: 'member_limit_usd', label: 'Chaque Membre' },
  { key: 'guest_limit_usd', label: 'Chaque Invité' },
]

interface Props {
  limits: Limits
  /** Set by the operator: no limit goes beyond. */
  capUsd: number
  onSave: (limits: Limits) => Promise<Outcome>
}

/**
 * The three limits of the organization (FR-1, FR-2). They are saved together, so one that is above
 * the cap (lowered since by the operator) keeps the others from being saved: it is told at once,
 * and pointed at when the server refuses. What was typed stays until it is saved.
 */
export function SpendingLimits({ limits, capUsd, onSave }: Props) {
  const titleId = useId()
  /** What was typed; an amount left alone follows the server. */
  const [typed, setTyped] = useState<Partial<Record<Key, string>>>({})
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  /** Why nothing was saved: `invalid` for something that is not an amount, else a code. */
  const [refusal, setRefusal] = useState<string | null>(null)
  const form = useRef<HTMLFormElement>(null)

  useEffect(() => {
    if (refusal === null) return
    form.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [refusal])

  const fields = FIELDS.map((field) => {
    const text = typed[field.key] ?? amountField(limits[field.key])
    const amount = parseAmount(text)
    let error: string | null = null
    if (amount === null) {
      if (refusal !== null) error = AMOUNT_EXPECTED
    } else if (amount > capUsd) {
      if (typed[field.key] === undefined) {
        error = `Cette limite dépasse le plafond, qui est maintenant de ${formatSpending(capUsd)} et s'applique à sa place. Baissez-la pour pouvoir enregistrer.`
      } else if (refusal !== null) error = `Trop haut : ${formatSpending(capUsd)} au plus.`
    }
    return { ...field, text, amount, error }
  })
  const [organization, member, guest] = fields.map((field) => field.amount)

  const onSubmit = async (e: FormEvent) => {
    e.preventDefault()
    if (saving) return
    setSaved(false)
    setRefusal(null)
    if (organization === null || member === null || guest === null) {
      setRefusal('invalid')
      return
    }
    setSaving(true)
    const code = await onSave({
      organization_limit_usd: organization,
      member_limit_usd: member,
      guest_limit_usd: guest,
    })
    setSaving(false)
    setRefusal(code)
    if (code !== null) return
    setTyped({})
    setSaved(true)
  }

  const faults = fields.filter((field) => field.error !== null).map(({ label }) => `« ${label} »`)

  return (
    <section aria-labelledby={titleId}>
      <h2 id={titleId} className="text-xl leading-snug font-bold">
        Limites de l'organisation
      </h2>
      <form ref={form} noValidate onSubmit={(e) => void onSubmit(e)} className="mt-4">
        <div className="grid gap-x-7 gap-y-6 split:grid-cols-3">
          {fields.map(({ key, label, text, error }) => (
            <AmountField
              key={key}
              label={label}
              error={error}
              value={text}
              onChange={(value) => {
                setTyped((current) => ({ ...current, [key]: value }))
                setSaved(false)
              }}
            />
          ))}
        </div>
        {refusal !== null && (
          <p role="alert" className="mt-5 max-w-[68ch] text-pretty text-danger">
            Rien n'a été enregistré.{' '}
            {refusal !== 'invalid' && `${messageFor(refusal, { platformCapUsd: capUsd })} `}
            {faults.length > 0 && `À corriger : ${faults.join(', ')}.`}
          </p>
        )}
        <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-2">
          <button type="submit" aria-disabled={saving} className={MAIN_BUTTON}>
            Enregistrer
          </button>
          <p role="status" className="text-sm text-muted">
            {saving ? 'Enregistrement…' : saved && "Limites enregistrées. Elles s'appliquent dès le prochain message."}
          </p>
        </div>
      </form>
      <div className="mt-3">
        <MoreAbout about="les limites de l'organisation">
          <p>
            Aucune ne peut dépasser {formatSpending(capUsd)}, le plafond fixé par la plateforme. 0 ne
            laisse que les modèles gratuits.
          </p>
          <p>
            « Chaque Membre » vaut aussi pour les Propriétaires et les Admins, « Chaque Invité » pour
            les assistants partagés avec cette personne.
          </p>
        </MoreAbout>
      </div>
    </section>
  )
}
