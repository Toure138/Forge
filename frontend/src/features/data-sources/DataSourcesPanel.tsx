import { useCallback, useEffect, useRef, useState } from 'react'
import {
  type ActiveOrganization,
  type DataSourceAdmin,
  type DataSourcesAdmin,
  createDataSource,
  deleteDataSource,
  listDataSourcesAdmin,
  openDataTables,
  reconnectDataSource,
  updateDataSource,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'
import { LEVEL_LABELS } from '../../lib/knowledgeBases'
import { BADGE, BUTTON, CONFIRM_DANGER, MAIN_BUTTON, QUIET_DANGER, SMALL_BUTTON } from '../agents/styles'
import { SOURCE_NAMES } from '../applications/originWords'
import { Icon } from '../layout/Icon'
import { MoreAbout } from '../layout/MoreAbout'
import { SourceForm } from './SourceForm'
import { TablesForm } from './TablesForm'
import { AUDIENCE_LABELS } from './sourceWords'

type Editing = { id: string | null; what: 'new' | 'settings' | 'connection' | 'tables' }
type Loaded =
  | { status: 'loading' }
  | { status: 'error'; message: string }
  | { status: 'ready'; data: DataSourcesAdmin }

/**
 * The databases of the organization (spec 052, FR-1 to FR-7): to connect one, to choose its tables
 * and who uses it. A password goes to the server and never comes back.
 */
export function DataSourcesPanel({
  organization: { id: orgId },
}: {
  organization: Pick<ActiveOrganization, 'id'>
}) {
  const [loaded, setLoaded] = useState<Loaded>({ status: 'loading' })
  const [asked, setAsked] = useState(0)
  const [editing, setEditing] = useState<Editing | null>(null)
  const [said, setSaid] = useState('')
  const top = useRef<HTMLDivElement>(null)

  useEffect(() => {
    let isCurrent = true
    listDataSourcesAdmin(orgId).then(
      (data) => isCurrent && setLoaded({ status: 'ready', data }),
      (error: unknown) => isCurrent && setLoaded({ status: 'error', message: errorMessage(error) }),
    )
    return () => {
      isCurrent = false
    }
  }, [orgId, asked])

  const close = useCallback((message = '') => {
    setEditing(null)
    setSaid(message)
    // The form that had the focus is gone.
    requestAnimationFrame(() => top.current?.focus())
  }, [])
  const put = (source: DataSourceAdmin) =>
    setLoaded((prev) => {
      if (prev.status !== 'ready') return prev
      const { sources } = prev.data
      const isNew = sources.every(({ id }) => id !== source.id)
      return {
        status: 'ready',
        data: {
          ...prev.data,
          sources: isNew ? [...sources, source] : sources.map((one) => (one.id === source.id ? source : one)),
        },
      }
    })

  if (loaded.status === 'loading') {
    return (
      <p role="status" className="text-muted">
        Chargement…
      </p>
    )
  }
  if (loaded.status === 'error') {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-danger">
          {loaded.message}
        </p>
        <button
          type="button"
          onClick={() => {
            setLoaded({ status: 'loading' })
            setAsked((n) => n + 1)
          }}
          className={BUTTON}
        >
          Réessayer
        </button>
      </div>
    )
  }
  const { available, hosts, sources, max_sources } = loaded.data
  /** Without any base, adding one is all there is to do. */
  const isFirst = available && sources.length === 0
  const isAdding = isFirst || editing?.what === 'new'
  return (
    <div ref={top} tabIndex={-1} className="space-y-4 outline-none">
      <h2 className="sr-only">Bases de données</h2>
      <p role="status" className={said === '' ? 'sr-only' : 'text-sm text-ok'}>
        {said}
      </p>
      {!available && (
        <div className="space-y-1">
          <p className="text-warn">À activer dans la configuration de l'installation.</p>
          <MoreAbout about="l'activation">
            <p>
              L'exploitant de Forge donne l'adresse de la base dans DATA_SOURCE_HOSTS, puis redémarre
              le serveur. Le guide est dans docs/bases-de-donnees.md.
            </p>
          </MoreAbout>
        </div>
      )}
      {available && !isAdding && sources.length < max_sources && (
        <button type="button" onClick={() => setEditing({ id: null, what: 'new' })} className={MAIN_BUTTON}>
          <Icon name="add" />
          Ajouter une base
        </button>
      )}
      {isAdding && (
        <SourceForm
          orgId={orgId}
          parts={['connection', 'settings']}
          hosts={hosts}
          submit="Ajouter"
          takesFocus={!isFirst}
          onCancel={isFirst ? null : () => close()}
          onSave={async ({ connection, settings }) => {
            const made = await createDataSource(orgId, { ...settings, connection })
            put(made)
            setSaid(`${made.name} : base ajoutée`)
            setEditing({ id: made.id, what: 'tables' })
          }}
        />
      )}
      {sources.length > 0 && (
        <ul aria-label="Bases de données" className="space-y-3">
          {sources.map((source) => {
            const what = editing?.id === source.id ? editing.what : null
            return (
              <li key={source.id} className="space-y-4 rounded-xl border border-line p-4">
                <Card
                  source={source}
                  available={available}
                  isEditing={what !== null}
                  onEdit={(part) => {
                    setSaid('')
                    setEditing({ id: source.id, what: part })
                  }}
                  onDelete={async () => {
                    await deleteDataSource(orgId, source.id)
                    setAsked((n) => n + 1)
                    close(`${source.name} : base retirée`)
                  }}
                />
                {what === 'tables' && (
                  <TablesForm
                    key="tables"
                    orgId={orgId}
                    source={source}
                    onCancel={() => close()}
                    onSave={async (tables) => {
                      put(await openDataTables(orgId, source.id, tables))
                      close(`${source.name} : tables enregistrées`)
                    }}
                  />
                )}
                {(what === 'settings' || what === 'connection') && (
                  <SourceForm
                    key={what}
                    orgId={orgId}
                    source={source}
                    parts={[what]}
                    hosts={hosts}
                    submit="Enregistrer"
                    onCancel={() => close()}
                    onSave={async ({ connection, settings }) => {
                      put(
                        what === 'settings'
                          ? await updateDataSource(orgId, source.id, settings)
                          : await reconnectDataSource(orgId, source.id, connection),
                      )
                      close(`${source.name} : enregistré`)
                    }}
                  />
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

function Card({
  source: { name, kind, host, port, database, username, level, audience, people, host_allowed, tables },
  available,
  isEditing,
  onEdit,
  onDelete,
}: {
  source: DataSourceAdmin
  available: boolean
  isEditing: boolean
  onEdit: (part: 'tables' | 'settings' | 'connection') => void
  onDelete: () => Promise<void>
}) {
  const [isAsking, setIsAsking] = useState(false)
  const [isDeleting, setIsDeleting] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const remove = async () => {
    if (isDeleting) return
    setIsDeleting(true)
    setError(null)
    try {
      await onDelete()
    } catch (err) {
      setError(errorMessage(err))
      setIsDeleting(false)
    }
  }
  const who = audience === 'chosen' ? `${AUDIENCE_LABELS.chosen} (${people.length})` : AUDIENCE_LABELS[audience]
  return (
    <div className="space-y-3">
      <div className="leading-snug wrap-anywhere">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold">{name}</h3>
          <p className={BADGE}>{SOURCE_NAMES[kind]}</p>
          {tables.length === 0 && <p className={`${BADGE} text-warn`}>Aucune table ouverte</p>}
        </div>
        <p className="text-sm text-muted">{`${username} sur ${database}, ${host}:${port}`}</p>
        <p className="text-sm text-muted">{`${LEVEL_LABELS[level]} · ${who}`}</p>
        {tables.length > 0 && (
          <p className="mt-1 text-sm">{`Tables : ${tables.map(({ label }) => label).join(', ')}`}</p>
        )}
        {!host_allowed && (
          <p className="mt-1 text-sm text-warn">L'adresse n'est plus permise sur cette installation.</p>
        )}
      </div>
      {!isEditing && !isAsking && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            disabled={!available || !host_allowed}
            onClick={() => onEdit('tables')}
            className={SMALL_BUTTON}
          >
            Tables<span className="sr-only"> : {name}</span>
          </button>
          <button type="button" onClick={() => onEdit('settings')} className={SMALL_BUTTON}>
            Accès<span className="sr-only"> : {name}</span>
          </button>
          <button
            type="button"
            disabled={!available}
            onClick={() => onEdit('connection')}
            className={SMALL_BUTTON}
          >
            Connexion<span className="sr-only"> : {name}</span>
          </button>
          <button type="button" onClick={() => setIsAsking(true)} className={QUIET_DANGER}>
            Retirer<span className="sr-only"> : {name}</span>
          </button>
        </div>
      )}
      {isAsking && (
        <div role="alertdialog" aria-label={`Retirer ${name}`} className="space-y-2">
          <p className="text-sm text-pretty">
            Retirer cette base ? Les données déjà jointes à une discussion restent jusqu'à leur date
            d'effacement.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" autoFocus onClick={() => setIsAsking(false)} className={SMALL_BUTTON}>
              Annuler
            </button>
            <button
              type="button"
              aria-disabled={isDeleting}
              onClick={() => void remove()}
              className={CONFIRM_DANGER}
            >
              {isDeleting ? 'Retrait…' : 'Retirer la base'}
            </button>
          </div>
        </div>
      )}
      {error !== null && (
        <p role="alert" className="text-sm text-danger">
          {error}
        </p>
      )}
    </div>
  )
}
