import { type FormEvent, type KeyboardEvent, useEffect, useId, useRef, useState } from 'react'
import { LEVEL_LABELS } from '../lib/knowledgeBases'
import { messageFor } from '../lib/errors'
import { PROVIDER_LABELS, modelRefLabel } from '../lib/models'
import { BUTTON, DANGER_BUTTON, FIELD, MAIN_BUTTON } from '../features/agents/styles'
import { CopilotExchange } from './CopilotExchange'
import { HandsPanel } from './HandsPanel'
import { nameOf, type Hands, useHands } from './useHands'
import { FORGE_ORIGIN } from './origin'
import { MAX_TEXT } from './pageAccess'
import { refusalMessage } from './refusals'
import { type Copilot, useCopilot } from './useCopilot'

const LEVELS = ['standard', 'confidential'] as const
const MAX_BASES = 10
const COUNT = new Intl.NumberFormat('fr-FR')

/** The panel beside the page (spec 042): every text of a page, a base or a model is plain React. */
export function CopilotPanel() {
  const copilot = useCopilot()
  const hands = useHands(copilot)
  const { link, failure, setup } = copilot

  return (
    <main className="flex h-dvh min-w-0 flex-col text-[0.9375rem] leading-normal">
      <h1 className="sr-only">Copilote Forge</h1>
      {link === 'unlinked' && <Unlinked />}
      {link === 'linked' && (
        <>
          <Header copilot={copilot} hands={hands} />
          {failure !== null && (
            <div role="alert" className="space-y-2 px-4 py-3 text-danger">
              <p>{failure}</p>
              <button type="button" onClick={copilot.retry} className={BUTTON}>
                Réessayer
              </button>
            </div>
          )}
          {failure === null && copilot.orgId === null && copilot.organizations.length === 0 && (
            <p className="px-4 py-3">{messageFor('permission_denied')}</p>
          )}
          {setup?.access === 'off' && (
            <p role="status" className="px-4 py-3 text-warn">
              {messageFor('copilot_off')}
            </p>
          )}
          <Thread copilot={copilot} hands={hands} />
          {setup !== null && setup.access !== 'off' && <Question copilot={copilot} hands={hands} />}
        </>
      )}
    </main>
  )
}

function Unlinked() {
  return (
    <div className="space-y-4 px-4 py-6">
      <p role="status">Ce navigateur n'est pas relié à Forge.</p>
      <a href={FORGE_ORIGIN} target="_blank" rel="noopener noreferrer" className={MAIN_BUTTON}>
        Ouvrir Forge
      </a>
    </div>
  )
}

/** Which page it is about, and what will leave of it. */
function Header({ copilot, hands }: { copilot: Copilot; hands: Hands }) {
  const { page, isLevelAllowed } = copilot
  const removed = useRef<HTMLDivElement>(null)
  const levelId = useId()

  return (
    <div
      ref={removed}
      tabIndex={-1}
      role="region"
      aria-label="Page partagée"
      className="max-h-[60dvh] shrink-0 overflow-y-auto border-b border-line px-4 py-3 outline-none"
    >
      <p role="status" className="sr-only">
        {page.status === 'reading' && 'Lecture de la page.'}
        {page.status === 'ready' && `Page : ${page.page.title || page.page.site}`}
      </p>
      {page.status === 'none' && <p className="text-muted">Aucune page partagée</p>}
      {page.status === 'reading' && <p aria-hidden>Lecture…</p>}
      {page.status === 'refused' && (
        <p role="alert" className="text-warn">
          {refusalMessage(page.refusal)}
        </p>
      )}
      {page.status === 'failed' && (
        <p role="alert" className="text-danger">
          {page.message}
        </p>
      )}
      {page.status === 'ready' && (
        <div className="space-y-2">
          <div>
            <p className="font-semibold break-words">{page.page.title || page.page.site}</p>
            <p className="text-sm break-all text-muted">
              {page.page.site}
              {page.page.selected && ' · texte sélectionné'}
            </p>
          </div>
          <fieldset>
            <legend id={levelId} className="sr-only">
              Niveau de cette page
            </legend>
            <div className="flex flex-wrap gap-x-5">
              {LEVELS.map((level) => (
                <label key={level} className="flex min-h-11 cursor-pointer items-center gap-2">
                  <input
                    type="radio"
                    name={levelId}
                    checked={page.level === level}
                    onChange={() => copilot.chooseLevel(level)}
                    className="size-4.5 accent-brand"
                  />
                  {LEVEL_LABELS[level]}
                </label>
              ))}
            </div>
          </fieldset>
          {page.level === null && <p className="text-sm text-warn">Choisissez un niveau.</p>}
          {!isLevelAllowed && (
            <p role="alert" className="text-sm text-warn">
              {messageFor('copilot_confidential_off')}
            </p>
          )}
          {page.page.cut && (
            <p className="text-sm text-warn">
              Page coupée à {COUNT.format(MAX_TEXT)} caractères.
            </p>
          )}
          <details className="text-sm">
            <summary className="min-h-11 cursor-pointer content-center underline">
              Voir ce qui part
            </summary>
            <p
              role="region"
              aria-label="Texte qui part"
              tabIndex={0}
              className="max-h-64 overflow-y-auto rounded-md border border-line p-3 break-words whitespace-pre-wrap"
            >
              {page.page.text}
            </p>
            {page.page.elements !== null && page.page.elements.length > 0 && (
              <>
                <h2 className="pt-2 font-semibold">Pour agir, aussi</h2>
                <ul
                  aria-label="Champs et boutons qui partent"
                  className="max-h-48 list-disc overflow-y-auto py-1 pl-5 break-words"
                >
                  {page.page.elements.map((element) => (
                    <li key={element.n}>
                      {nameOf(element)}
                      {element.options.length > 0 && ` (${element.options.filter(Boolean).join(', ')})`}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </details>
          {hands.needsNewLink && (
            <p className="text-sm text-warn">
              {messageFor('copilot_link_cannot_act')}{' '}
              <a href={FORGE_ORIGIN} target="_blank" rel="noopener noreferrer" className="underline">
                Ouvrir Forge
              </a>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={`${BUTTON} px-3!`}
              onClick={() => {
                copilot.removePage()
                removed.current?.focus()
              }}
            >
              Retirer la page
            </button>
            <button
              type="button"
              className={`${DANGER_BUTTON} px-3!`}
              onClick={() => {
                void copilot.forbidSite()
                removed.current?.focus()
              }}
            >
              Ne plus lire ce site
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function Thread({ copilot, hands }: { copilot: Copilot; hands: Hands }) {
  const { exchanges, orgId, canAsk } = copilot
  const last = exchanges.at(-1)
  return (
    <div className="min-h-24 flex-1 space-y-6 overflow-y-auto px-4 py-4">
      <p role="status" className="sr-only">
        {last?.status === 'running' && 'Réponse en cours.'}
        {last?.status === 'done' && 'Réponse terminée.'}
        {last?.status === 'stopped' && 'Réponse arrêtée.'}
      </p>
      {orgId !== null &&
        exchanges.map((exchange) => (
          <CopilotExchange
            key={exchange.key}
            orgId={orgId}
            exchange={exchange}
            canAnswer={canAsk}
            onAnswerHere={() => void copilot.send(exchange.question, exchange)}
          />
        ))}
      <HandsPanel hands={hands} />
      <Settings copilot={copilot} />
    </div>
  )
}

function Question({ copilot, hands }: { copilot: Copilot; hands: Hands }) {
  const { isRunning, canAsk, selected, models, isNew, setup, bases } = copilot
  const [text, setText] = useState('')
  const [refused, setRefused] = useState<string | null>(null)
  const field = useRef<HTMLTextAreaElement>(null)
  const isReady = canAsk && !hands.isBusy && text.trim() !== ''

  const submit = async (send: (question: string) => Promise<{ refused: string } | null>) => {
    const question = text.trim()
    setText('')
    setRefused(null)
    const answer = await send(question)
    if (answer === null) return
    setRefused(answer.refused)
    setText((typed) => (typed === '' ? question : typed))
    field.current?.focus()
  }
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return
    e.preventDefault()
    if (isReady) void submit(copilot.send)
  }

  const toggle = (id: string, isChecked: boolean) =>
    copilot.setBases(isChecked ? [...bases, id] : bases.filter((other) => other !== id))

  return (
    <form
      // The gestures to read again take the whole panel; what is typed here stays.
      hidden={!['idle', 'asking'].includes(hands.state.step)}
      onSubmit={(e: FormEvent) => {
        e.preventDefault()
        if (isReady) void submit(copilot.send)
      }}
      className="shrink-0 space-y-2 border-t border-line px-4 py-3"
    >
      {refused !== null && (
        <p role="alert" className="text-danger">
          {refused}
        </p>
      )}
      <textarea
        ref={field}
        aria-label="Votre question"
        placeholder="Votre question"
        rows={2}
        maxLength={2_000}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={onKeyDown}
        className={`${FIELD} resize-y`}
      />
      <div className="flex flex-wrap items-center gap-2">
        {isRunning ? (
          <button type="button" onClick={copilot.stop} className={MAIN_BUTTON}>
            Arrêter
          </button>
        ) : (
          <button type="submit" aria-disabled={!isReady} className={`${MAIN_BUTTON} aria-disabled:bg-control aria-disabled:text-muted`}>
            Envoyer
          </button>
        )}
        {hands.canAct && (
          <button
            type="button"
            aria-disabled={text.trim() === ''}
            onClick={() => text.trim() !== '' && void submit(hands.propose)}
            className={`${BUTTON} aria-disabled:text-muted`}
          >
            Agir sur la page
          </button>
        )}
        {!isNew && (
          <button type="button" onClick={copilot.startAgain} className={BUTTON}>
            Nouvelle conversation
          </button>
        )}
      </div>
      {setup !== null && setup.knowledge_bases.length > 0 && (
        // Closed again once the conversation has begun: the room goes to the answer.
        <details key={String(isNew)}>
          <summary className="min-h-11 cursor-pointer content-center">
            Bases{bases.length > 0 && ` (${bases.length})`}
          </summary>
          <fieldset disabled={!isNew} className="max-h-48 overflow-y-auto">
            <legend className="sr-only">Bases de la conversation</legend>
            {setup.knowledge_bases.map((base) => (
              <label key={base.id} className="flex min-h-11 items-center gap-2 break-words">
                <input
                  type="checkbox"
                  checked={bases.includes(base.id)}
                  disabled={bases.length >= MAX_BASES && !bases.includes(base.id)}
                  onChange={(e) => toggle(base.id, e.target.checked)}
                  className="size-4.5 shrink-0 accent-brand"
                />
                <span className="min-w-0">
                  {base.name}
                  {base.confidential && (
                    <span className="text-muted"> ({LEVEL_LABELS.confidential})</span>
                  )}
                </span>
              </label>
            ))}
          </fieldset>
        </details>
      )}
      <ModelChoice copilot={copilot} selected={selected} models={models} />
    </form>
  )
}

/** Which model, hence who receives the text (FR-13); fixed once the conversation has begun. */
function ModelChoice({
  copilot,
  selected,
  models,
}: { copilot: Copilot } & Pick<Copilot, 'selected' | 'models'>) {
  if (!copilot.isNew) {
    return selected ? <p className="text-sm text-muted">{modelRefLabel(selected)}</p> : null
  }
  if (models.status === 'loading') return <p className="text-sm text-muted">Chargement des modèles…</p>
  if (models.status === 'failed') {
    return (
      <p role="alert" className="text-sm text-danger">
        {models.message}
      </p>
    )
  }
  const { models: offered, not_permitted_for_confidential: others } = models.models
  if (offered.length === 0) {
    return (
      <p role="alert" className="text-sm text-warn">
        {messageFor(others.length > 0 ? 'no_confidential_model' : 'no_usable_model')}
      </p>
    )
  }
  return (
    <div className="text-sm">
      <select
        aria-label="Modèle"
        value={selected?.id ?? ''}
        onChange={(e) => copilot.chooseModel(e.target.value)}
        className="min-h-11 w-full max-w-full cursor-pointer truncate rounded-lg bg-control px-2 font-medium"
      >
        {selected === undefined && (
          <option value="" disabled>
            Choisissez un modèle
          </option>
        )}
        {offered.map((model) => (
          <option key={model.id} value={model.id}>
            {modelRefLabel(model)}
          </option>
        ))}
      </select>
      {selected && (
        <p className="pt-1 text-muted">Envoyé à : {PROVIDER_LABELS[selected.provider]}</p>
      )}
    </div>
  )
}

/** What Chrome lets the copilot act on, site by site (spec 043, FR-18). */
function useGivenSites() {
  const [sites, setSites] = useState<string[]>([])
  const load = async () => {
    const { origins = [] } = await chrome.permissions.getAll()
    setSites(origins.map((origin) => origin.replace(/\/\*$/, '')).filter((site) => site !== FORGE_ORIGIN))
  }
  const withdraw = async (site: string) => {
    await chrome.permissions.remove({ origins: [`${site}/*`] })
    await load()
  }
  return { sites, load, withdraw }
}

function Settings({ copilot }: { copilot: Copilot }) {
  const { organizations, orgId, mySites } = copilot
  const [isCutting, setCutting] = useState(false)
  const { sites: actionSites, load, withdraw } = useGivenSites()
  const confirm = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (isCutting) confirm.current?.focus()
  }, [isCutting])

  return (
    <details className="text-sm" onToggle={(e) => e.currentTarget.open && void load()}>
      <summary className="min-h-11 cursor-pointer content-center text-muted">Réglages</summary>
      <div className="space-y-4 pt-2">
        {organizations.length > 1 && (
          <label className="block space-y-1.5">
            <span className="font-semibold">Organisation</span>
            <select
              value={orgId ?? ''}
              onChange={(e) => copilot.chooseOrganization(e.target.value)}
              className={FIELD}
            >
              {organizations.map((organization) => (
                <option key={organization.id} value={organization.id}>
                  {organization.name}
                </option>
              ))}
            </select>
          </label>
        )}
        {mySites.length > 0 && (
          <div>
            <h2 className="font-semibold">Sites que je ne partage pas</h2>
            <ul>
              {mySites.map((site) => (
                <li key={site} className="flex items-center justify-between gap-2 py-1">
                  <span className="min-w-0 break-all">{site}</span>
                  <button
                    type="button"
                    aria-label={`Autoriser ${site}`}
                    onClick={() => void copilot.allowSite(site)}
                    className={BUTTON}
                  >
                    Autoriser
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {actionSites.length > 0 && (
          <div>
            <h2 className="font-semibold">Sites où j'ai permis d'agir</h2>
            <ul>
              {actionSites.map((site) => (
                <li key={site} className="flex items-center justify-between gap-2 py-1">
                  <span className="min-w-0 break-all">{site}</span>
                  <button
                    type="button"
                    aria-label={`Retirer ${site}`}
                    onClick={() => void withdraw(site)}
                    className={BUTTON}
                  >
                    Retirer
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {isCutting ? (
          <div className="flex flex-wrap gap-2">
            <button
              ref={confirm}
              type="button"
              onClick={() => void copilot.cut()}
              className={DANGER_BUTTON}
            >
              Couper ce navigateur
            </button>
            <button type="button" onClick={() => setCutting(false)} className={BUTTON}>
              Annuler
            </button>
          </div>
        ) : (
          <button type="button" onClick={() => setCutting(true)} className={DANGER_BUTTON}>
            Couper le lien
          </button>
        )}
      </div>
    </details>
  )
}
