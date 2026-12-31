import { type FormEvent, useCallback, useEffect, useRef, useState } from 'react'
import {
  type RegistryServer,
  type RegistryServers,
  searchRegistry,
  updateRegistry,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { formatDate, formatDateTime } from '../../lib/format'
import { BADGE, FIELD, MAIN_BUTTON, QUIET_BUTTON, SMALL_BUTTON } from '../agents/styles'
import { type Asked, PickDialog, Shown, StepTitle } from '../applications/PickDialog'
import { Icon } from '../layout/Icon'
import { count, STATE_COLORS, STATE_LABELS } from './serverWords'

const PROBLEMS = {
  unreachable: 'Le registre ne répond pas.',
  unreadable: 'Le registre a changé de format.',
  too_large: 'Le registre est trop volumineux.',
} as const
/** While the worker copies it. */
const EVERY_MS = 5_000

/**
 * The servers of the official MCP registry (spec 054, FR-1 to FR-8), from the copy kept by Forge.
 * To see one adds nothing. All that a sheet says was written by its publisher: React text only.
 */
export function RegistryCatalogue({
  orgId,
  onAdd,
  onClose,
}: {
  orgId: string
  /** To the form of a server, whose level and secret are given there. */
  onAdd: (server: RegistryServer) => void
  onClose: () => void
}) {
  const field = useRef<HTMLInputElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const [words, setWords] = useState('')
  const [search, setSearch] = useState({ words: '', page: 1, asks: 0 })
  const [asked, setAsked] = useState<Asked<RegistryServers>>({ status: 'asking' })
  const [one, setOne] = useState<RegistryServer | null>(null)
  const [refusal, setRefusal] = useState<string | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    searchRegistry(orgId, search.words, search.page, controller.signal).then(
      (found) =>
        !controller.signal.aborted &&
        setAsked((prev) => ({
          status: 'found',
          found:
            search.page > 1 && prev.status === 'found'
              ? { ...found, servers: [...prev.found.servers, ...found.servers] }
              : found,
        })),
      (error: unknown) =>
        !controller.signal.aborted &&
        setAsked({ status: 'refused', message: errorMessage(error) }),
    )
    return () => controller.abort()
  }, [orgId, search])

  const again = useCallback(
    () => setSearch((prev) => ({ ...prev, page: 1, asks: prev.asks + 1 })),
    [],
  )
  const isRunning = asked.status === 'found' && asked.found.update.running
  useEffect(() => {
    if (!isRunning) return
    const timer = setInterval(again, EVERY_MS)
    return () => clearInterval(timer)
  }, [isRunning, again])

  const isOnSheet = one !== null
  useEffect(() => {
    if (isOnSheet) title.current?.focus()
    else field.current?.focus()
  }, [isOnSheet])

  const onSearch = (e: FormEvent) => {
    e.preventDefault()
    setSearch((prev) => ({ words: words.trim(), page: 1, asks: prev.asks + 1 }))
  }
  const onUpdate = () => {
    setRefusal(null)
    updateRegistry(orgId).then(again, (error: unknown) => setRefusal(errorMessage(error)))
  }

  return (
    <PickDialog
      label="Registre MCP"
      onClose={onClose}
      footer={
        one !== null && (
          <div className="flex flex-wrap items-center justify-between gap-3">
            <p className="min-w-0 flex-1 text-sm text-pretty">{nextStep(one)}</p>
            {one.state === 'verified' && (
              <button type="button" onClick={() => onAdd(one)} className={MAIN_BUTTON}>
                Ajouter
              </button>
            )}
          </div>
        )
      }
    >
      {one !== null ? (
        <div className="space-y-4">
          <button type="button" onClick={() => setOne(null)} className={`${QUIET_BUTTON} -ml-2`}>
            <Icon name="back" />
            Serveurs
          </button>
          <StepTitle titleRef={title} text={one.title} detail={one.name} />
          <State state={one.state} />
          {one.description !== '' && <p className="wrap-anywhere">{one.description}</p>}
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
            <Fact name="Adresse" value={one.url} />
            <Fact name="Version" value={`${one.version}, publiée le ${formatDate(one.published_at)}`} />
            <Fact name="Secret" value={one.needs_secret ? "À demander à l'éditeur" : 'Aucun annoncé'} />
            {one.same_address.length > 0 && (
              <Fact name="Même adresse" value={one.same_address.join(', ')} />
            )}
          </dl>
          {one.deprecated && <p className="text-warn">Son éditeur ne l'entretient plus.</p>}
        </div>
      ) : (
        <div className="space-y-4">
          <form onSubmit={onSearch} className="flex gap-2">
            <input
              ref={field}
              type="search"
              autoComplete="off"
              maxLength={100}
              aria-label="Nom ou usage"
              placeholder="Nom ou usage"
              value={words}
              onChange={(e) => setWords(e.target.value)}
              className={FIELD}
            />
            <button type="submit" className={MAIN_BUTTON}>
              Chercher
            </button>
          </form>
          <Shown waiting="Chargement…" asked={asked} onRetry={again}>
            {(found) => (
              <>
                <Copy found={found} refusal={refusal} onUpdate={onUpdate} />
                {found.servers.length === 0 && found.update.servers > 0 && (
                  <p role="status" className="text-muted">
                    Aucun serveur ne correspond.
                  </p>
                )}
                <ul aria-label="Serveurs du registre" className="divide-y divide-line">
                  {found.servers.map((server) => (
                    <li key={server.name}>
                      <button
                        type="button"
                        onClick={() => setOne(server)}
                        className="flex min-h-14 w-full cursor-pointer items-start justify-between gap-3 rounded-lg px-2 py-2.5 text-left hover:bg-control"
                      >
                        <span className="min-w-0 leading-snug wrap-anywhere">
                          <span className="block font-medium">{server.title}</span>
                          <span className="block text-sm text-muted">{server.host}</span>
                        </span>
                        <State state={server.state} />
                      </button>
                    </li>
                  ))}
                </ul>
                {found.has_more && (
                  <button
                    type="button"
                    onClick={() => setSearch((prev) => ({ ...prev, page: found.page + 1 }))}
                    className={SMALL_BUTTON}
                  >
                    Afficher la suite
                  </button>
                )}
              </>
            )}
          </Shown>
        </div>
      )}
    </PickDialog>
  )
}

function nextStep({ state, host }: RegistryServer): string {
  switch (state) {
    case 'discovered':
      return `L'exploitant de Forge doit d'abord permettre ${host}.`
    case 'verified':
      return 'Tous ses outils arrivent fermés.'
    default:
      return 'Déjà dans votre organisation.'
  }
}

export function State({ state }: { state: RegistryServer['state'] }) {
  return <span className={`${BADGE} ${STATE_COLORS[state]}`}>{STATE_LABELS[state]}</span>
}

function Fact({ name, value }: { name: string; value: string }) {
  return (
    <>
      <dt className="text-muted">{name}</dt>
      <dd className="min-w-0 wrap-anywhere">{value}</dd>
    </>
  )
}

/** Of when the copy is, and to ask for another. */
function Copy({
  found: { available, update },
  refusal,
  onUpdate,
}: {
  found: RegistryServers
  refusal: string | null
  onUpdate: () => void
}) {
  const { updated_at, running, problem, servers, left_out } = update
  return (
    <div className="space-y-1 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p role="status" className="text-muted">
          {running
            ? 'Mise à jour en cours…'
            : updated_at === null
              ? 'Pas encore copié.'
              : `${count(servers, 'serveur', 'serveurs')}, mis à jour le ${formatDateTime(updated_at)}`}
        </p>
        {available && !running && (
          <button type="button" onClick={onUpdate} className={SMALL_BUTTON}>
            Mettre à jour
          </button>
        )}
      </div>
      {!available && <p className="text-warn">Coupé dans la configuration de l'installation.</p>}
      {problem !== null && !running && (
        <p className="text-warn">{`${PROBLEMS[problem]} La copie précédente est gardée.`}</p>
      )}
      {left_out > 0 && (
        <p className="text-muted">
          {`${count(left_out, 'autre fiche', 'autres fiches')} : programmes à installer, ou adresses que Forge ne joint pas.`}
        </p>
      )}
      {refusal !== null && (
        <p role="alert" className="text-danger">
          {refusal}
        </p>
      )}
    </div>
  )
}
