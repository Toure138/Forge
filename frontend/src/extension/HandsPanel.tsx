import { type ReactNode, useEffect, useId, useRef } from 'react'
import { BUTTON, DARK_BUTTON, FIELD, MAIN_BUTTON } from '../features/agents/styles'
import type { FormField, SeenElement } from './hands'
import { forbidden } from './rules'
import { type HandItem, type Hands, type HandsState, nameOf } from './useHands'

const STATES: Readonly<Record<HandItem['state'], string>> = {
  waiting: 'En attente',
  doing: 'En cours',
  done: 'Fait',
  refused: 'Refusé par la page',
  uncertain: 'Incertain',
  changed: 'La page a changé',
  unseen: 'Masqué dans la page',
  interrupted: 'Interrompu',
  declined: 'Non fait',
}
const ENDINGS = {
  done: 'Terminé',
  stopped: 'Arrêté',
  changed: 'Arrêté : la page a changé',
  declined: 'Annulé',
} as const
const VERBS: Readonly<Record<HandItem['kind'], string>> = {
  fill: 'Écrire',
  choose: 'Choisir',
  check: 'Cocher',
  uncheck: 'Décocher',
  click: 'Cliquer',
  scroll: 'Faire défiler jusque-là',
}
const isWritten = ({ kind }: HandItem) => kind === 'fill' || kind === 'choose'
const plural = (count: number, one: string, several: string) => `${count} ${count === 1 ? one : several}`

/**
 * What the copilot proposes to do on the page, then does (spec 043, FR-6 to FR-8, FR-22). Every
 * name and every value is untrusted: plain React text.
 */
export function HandsPanel({ hands }: { hands: Hands }) {
  const { state } = hands
  if (state.step === 'idle') return null
  return (
    <section aria-label="Action sur la page" className="space-y-3 border-t border-line pt-4">
      {state.step === 'asking' && (
        <>
          <p role="status">Préparation…</p>
          <button type="button" onClick={hands.stop} className={BUTTON}>
            Arrêter
          </button>
        </>
      )}
      {state.step === 'proposed' && <Proposed state={state} hands={hands} />}
      {state.step === 'acting' && (
        <>
          <Title key="acting">Action en cours</Title>
          <Progress items={state.items} />
          <button type="button" onClick={hands.stop} className={MAIN_BUTTON}>
            Arrêter
          </button>
        </>
      )}
      {state.step === 'confirming' && (
        <Confirming key={state.item.tag} state={state} hands={hands} />
      )}
      {state.step === 'over' && <Over state={state} hands={hands} />}
    </section>
  )
}

/** Takes the focus when what it names begins: never a button, that a key too many would press. */
function Title({ children }: { children: ReactNode }) {
  const title = useRef<HTMLHeadingElement>(null)
  useEffect(() => title.current?.focus(), [])
  return (
    <h2 ref={title} tabIndex={-1} className="font-semibold break-words outline-none">
      {children}
    </h2>
  )
}

function Tag({ children }: { children: string }) {
  return (
    <span className="grid h-6 min-w-6 shrink-0 place-items-center rounded-md bg-control px-1.5 text-sm font-semibold">
      {children}
    </span>
  )
}

type Of<Step extends HandsState['step']> = Extract<HandsState, { step: Step }>

function Proposed({ state, hands }: { state: Of<'proposed'>; hands: Hands }) {
  const { items, byHand, refused } = state
  const written = items.filter((one) => !one.engaging && one.kind !== 'scroll').length
  const isBlocked = items.some((one) => one.problem !== null)
  return (
    <>
      <Title>{items.length === 0 ? 'Rien à faire pour le copilote' : plural(items.length, 'geste proposé', 'gestes proposés')}</Title>
      {items.length > 0 && (
        <ol className="space-y-4">
          {items.map((item) => (
            <li key={item.tag} className="space-y-1.5">
              <Item item={item} hands={hands} />
            </li>
          ))}
        </ol>
      )}
      {byHand.length > 0 && (
        <div>
          <h3 className="font-semibold">À faire vous-même</h3>
          <ul className="list-disc pl-5 break-words">
            {byHand.map((name) => (
              <li key={name}>{name}</li>
            ))}
          </ul>
        </div>
      )}
      {refused !== null && (
        <p role="alert" className="text-warn">
          {refused}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {items.length > 0 && (
          <button
            type="button"
            aria-disabled={isBlocked}
            onClick={() => !isBlocked && void hands.accept()}
            className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}
          >
            {written > 0 ? `Remplir ${plural(written, 'champ', 'champs')}` : 'Continuer'}
          </button>
        )}
        <button type="button" onClick={() => void hands.cancel()} className={BUTTON}>
          {items.length > 0 ? 'Annuler' : 'Fermer'}
        </button>
      </div>
    </>
  )
}

function Item({ item, hands }: { item: HandItem; hands: Hands }) {
  const { tag, element, value, source, flagged, engaging, problem } = item
  const id = useId()
  const name = nameOf(element)
  return (
    <>
      <div className="flex items-start gap-2">
        <Tag>{tag}</Tag>
        <label htmlFor={isWritten(item) ? id : undefined} className="min-w-0 flex-1 break-words">
          {isWritten(item) ? name : `${VERBS[item.kind]} : ${name}`}
        </label>
        <button
          type="button"
          aria-label={`Retirer ${name}`}
          onClick={() => hands.remove(tag)}
          className={`${BUTTON} -my-1.5`}
        >
          Retirer
        </button>
      </div>
      {isWritten(item) && (
        <>
          {element.filled && (
            <p className="text-sm break-words text-muted">Avant : {element.value}</p>
          )}
          <ValueField
            id={id}
            element={element}
            value={value}
            problemId={problem === null ? undefined : `${id}-problem`}
            onChange={(next) => hands.edit(tag, next)}
          />
          {problem !== null && (
            <p id={`${id}-problem`} role="alert" className="text-sm text-danger">
              {problem}
            </p>
          )}
        </>
      )}
      {item.origin !== null && (source === null ? <Origin item={item} /> : (
        <details className="text-sm">
          <summary className="min-h-11 cursor-pointer content-center break-words underline">
            {source.document_name}
          </summary>
          <p className="max-h-48 overflow-y-auto rounded-md border border-line p-3 break-words whitespace-pre-wrap">
            {source.text}
          </p>
        </details>
      ))}
      {flagged && <p className="text-sm font-semibold text-warn">À vérifier</p>}
      {engaging && <p className="text-sm text-muted">Confirmation à part</p>}
    </>
  )
}

function Origin({ item }: { item: HandItem }) {
  const from = { person: 'Votre demande', page: 'La page', written: 'Texte rédigé', document: 'Document' }
  return item.origin === null ? null : <p className="text-sm text-muted">{from[item.origin]}</p>
}

interface FieldProps {
  id: string
  element: SeenElement
  value: string
  problemId: string | undefined
  onChange: (value: string) => void
}

function ValueField({ id, element, value, problemId, onChange }: FieldProps) {
  const common = {
    id,
    value,
    className: FIELD,
    'aria-invalid': problemId !== undefined,
    'aria-describedby': problemId,
  }
  if (element.kind === 'choice') {
    return (
      <select {...common} onChange={(e) => onChange(e.target.value)}>
        {element.options.map((option, at) => (
          <option key={at} value={option}>
            {option}
          </option>
        ))}
      </select>
    )
  }
  if (element.kind === 'long_text') {
    return (
      <textarea {...common} rows={5} maxLength={5_000} onChange={(e) => onChange(e.target.value)} />
    )
  }
  return (
    <input
      {...common}
      type={element.kind === 'date' ? 'date' : 'text'}
      inputMode={element.kind === 'number' ? 'decimal' : undefined}
      maxLength={200}
      autoComplete="off"
      onChange={(e) => onChange(e.target.value)}
    />
  )
}

function Progress({ items }: { items: readonly HandItem[] }) {
  const doing = items.find((one) => one.state === 'doing')
  return (
    <>
      <p role="status" className="sr-only">
        {doing && `${doing.tag}, ${nameOf(doing.element)}`}
      </p>
      <ol className="space-y-1.5">
        {items.map((item) => (
          <li key={item.tag} className="flex items-start gap-2">
            <Tag>{item.tag}</Tag>
            <span className="min-w-0 flex-1 break-words">{nameOf(item.element)}</span>
            <span
              className={`text-sm ${item.state === 'done' ? 'text-ok' : item.state === 'waiting' || item.state === 'doing' ? 'text-muted' : 'text-warn'}`}
            >
              {STATES[item.state]}
            </span>
          </li>
        ))}
      </ol>
    </>
  )
}

/** One agreement for one gesture that engages: the button, the site, and what leaves (FR-8). */
function Confirming({ state, hands }: { state: Of<'confirming'>; hands: Hands }) {
  const { item, form, site } = state
  const name = nameOf(item.element)
  const verb = item.kind === 'click' ? 'Cliquer sur' : VERBS[item.kind]
  return (
    <>
      <Title>
        {verb} « {name} » ?
      </Title>
      <p className="break-all text-muted">{site}</p>
      {isWritten(item) && <p className="break-words whitespace-pre-wrap">{item.value}</p>}
      {form.to !== null && (
        <p className="font-semibold break-all text-warn">Envoyé à un autre site : {form.to}</p>
      )}
      {form.fields.length > 0 && (
        <dl
          aria-label="Ce qui est dans la page"
          tabIndex={0}
          className="max-h-64 space-y-2 overflow-y-auto rounded-md border border-line p-3"
        >
          {form.fields.map((field, at) => (
            <div key={at}>
              <dt className="text-sm break-words text-muted">{nameOf(field)}</dt>
              <dd className="break-words whitespace-pre-wrap">{shownValue(field)}</dd>
            </div>
          ))}
        </dl>
      )}
      {form.more > 0 && (
        <p className="text-sm text-warn">{plural(form.more, 'autre champ rempli', 'autres champs remplis')}</p>
      )}
      {form.hidden > 0 && (
        <p className="text-sm text-muted">{plural(form.hidden, 'champ caché', 'champs cachés')}</p>
      )}
      <div className="flex flex-wrap gap-2">
        <button type="button" onClick={() => hands.confirm(true)} className={DARK_BUTTON}>
          Confirmer
        </button>
        <button type="button" onClick={() => hands.confirm(false)} className={BUTTON}>
          Ne pas le faire
        </button>
        <button type="button" onClick={hands.stop} className={BUTTON}>
          Arrêter
        </button>
      </div>
    </>
  )
}

/** A secret that the person typed stays where it is. */
function shownValue(field: FormField): string {
  if (field.kind === 'check') return 'Coché'
  return field.signs.type === 'password' || forbidden(field) !== null ? '••••' : field.value
}

function Over({ state, hands }: { state: Of<'over'>; hands: Hands }) {
  const { items, ending, said, canUndo, undone, message } = state
  return (
    <>
      <Title>{ENDINGS[ending]}</Title>
      {message !== null && (
        <p role="alert" className="text-warn">
          {message}
        </p>
      )}
      <Progress items={items} />
      {said.length > 0 && (
        <div>
          <h3 className="font-semibold">La page affiche</h3>
          {said.map((text) => (
            <p key={text} className="break-words">
              « {text} »
            </p>
          ))}
        </div>
      )}
      <p role="status" className="empty:hidden">
        {undone !== null &&
          `${plural(undone.restored, 'valeur remise', 'valeurs remises')}${undone.kept > 0 ? `, ${undone.kept} non` : ''}`}
      </p>
      <div className="flex flex-wrap gap-2">
        {canUndo && (
          <button type="button" onClick={() => void hands.undo()} className={BUTTON}>
            Remettre comme avant
          </button>
        )}
        <button type="button" onClick={hands.close} className={MAIN_BUTTON}>
          Terminer
        </button>
      </div>
    </>
  )
}
