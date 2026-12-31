import { type ReactNode, useEffect, useRef, useState } from 'react'
import {
  type ConfiguredAgentDetail,
  type ConfiguredAgentVersion,
  type ConfiguredAgentVersionItem,
  deleteConfiguredAgentVersion,
  getConfiguredAgentVersion,
  listConfiguredAgentVersions,
} from '../../lib/api'
import { AGENT_FIELD_LABELS } from '../../lib/agents'
import { messageFor } from '../../lib/errors'
import { formatDateTime } from '../../lib/format'
import { useArrival } from '../chat/useArrival'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'
import { AgentRow, Facts } from './Catalogue'
import { ConfirmBox } from './ConfirmBox'
import { SidePane } from './SidePane'
import { BUTTON, DANGER_BUTTON, ROUND_BUTTON, coveredBy } from './styles'
import { codeOf } from './useConfiguredAgents'

interface Props {
  orgId: string
  agent: ConfiguredAgentDetail
  /** What is typed would be replaced too. */
  hasUnsaved: boolean
  /** The name of a model, or its id when it is no longer offered. */
  modelLabel: (modelId: string) => string
  onBack: () => void
  onRestore: (number: number) => void
}

type Loaded<T> = { status: 'error'; code: string } | { status: 'ready'; value: T } | null

/** The versions kept of an agent of mine, the last one first, to read or to take back (FR-15). */
export function AgentVersions(props: Props) {
  const { orgId, agent, onBack } = props
  const [versions, setVersions] = useState<Loaded<ConfiguredAgentVersionItem[]>>(null)
  const [reading, setReading] = useState(0)
  const [chosen, setChosen] = useState<number | null>(null)
  const [paneOpen, setPaneOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const title = useArrival<HTMLHeadingElement>()

  useEffect(() => {
    let mounted = true
    listConfiguredAgentVersions(orgId, agent.id).then(
      (value) => mounted && setVersions({ status: 'ready', value }),
      (error: unknown) => mounted && setVersions({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, agent.id, reading])

  // On a phone, the title is hidden until the pane is closed: the focus waits for it.
  useEffect(() => {
    if (notice !== '') title.current?.focus()
  }, [notice, title])

  const list = versions?.status === 'ready' ? versions.value : []
  const shown = list.find((version) => version.number === chosen) ?? list.at(0)

  return (
    <div className="relative isolate flex h-full flex-col split:[--source:46%]">
      <PageHeader className={`mr-(--source,0px) ${coveredBy(paneOpen)}`}>
        <button
          type="button"
          aria-label="Retour à l'assistant"
          onClick={onBack}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <div className="min-w-0 flex-1">
          <h1
            ref={title}
            tabIndex={-1}
            className="truncate text-xl leading-tight font-bold outline-none"
          >
            Versions
          </h1>
          <p className="truncate text-sm text-muted">{agent.name}</p>
        </div>
      </PageHeader>
      <div className={`mr-(--source,0px) min-h-0 flex-1 overflow-y-auto ${coveredBy(paneOpen)}`}>
        <div className="mx-auto max-w-180 px-4 pt-3.5 pb-10 split:px-7">
          <p role="status" className="px-3.5 text-sm text-muted">
            {notice}
          </p>
          {versions === null && <p className="px-3.5 text-muted">Chargement des versions…</p>}
          {versions?.status === 'error' && (
            <p role="alert" className="px-3.5 text-danger">
              {messageFor(versions.code)}
            </p>
          )}
          <ul>
            {list.map((version) => (
              <AgentRow
                key={version.number}
                name={`Version ${version.number}`}
                tag={version.is_published ? 'Publiée' : undefined}
                detail={version.changed_fields.map((field) => AGENT_FIELD_LABELS[field]).join(', ')}
                side={formatDateTime(version.published_at)}
                current={version === shown}
                onOpen={() => {
                  setChosen(version.number)
                  setPaneOpen(true)
                }}
              />
            ))}
          </ul>
        </div>
      </div>
      <SidePane label="Contenu de la version" open={paneOpen} onClose={() => setPaneOpen(false)}>
        {shown !== undefined && (
          <Version
            key={shown.number}
            {...props}
            number={shown.number}
            onDeleted={() => {
              setNotice(`Version ${shown.number} supprimée.`)
              setPaneOpen(false)
              setChosen(null)
              setReading((n) => n + 1)
            }}
          />
        )}
      </SidePane>
    </div>
  )
}

function Version({
  orgId,
  agent,
  number,
  hasUnsaved,
  modelLabel,
  onRestore,
  onDeleted,
}: Props & { number: number; onDeleted: () => void }) {
  const [loaded, setLoaded] = useState<Loaded<ConfiguredAgentVersion>>(null)
  const [asking, setAsking] = useState<'restore' | 'delete' | null>(null)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)
  const mounted = useRef(true)

  useEffect(() => {
    mounted.current = true
    getConfiguredAgentVersion(orgId, agent.id, number).then(
      (value) => mounted.current && setLoaded({ status: 'ready', value }),
      (error: unknown) =>
        mounted.current && setLoaded({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted.current = false
    }
  }, [orgId, agent.id, number])

  if (loaded === null) return <p className="text-muted">Chargement de la version…</p>
  if (loaded.status === 'error') {
    return (
      <p role="alert" className="text-danger">
        {messageFor(loaded.code)}
      </p>
    )
  }
  const { value: version } = loaded

  const remove = async () => {
    setBusy(true)
    setFailure(null)
    try {
      await deleteConfiguredAgentVersion(orgId, agent.id, number)
      if (mounted.current) onDeleted()
    } catch (error) {
      setFailure(messageFor(codeOf(error)))
      setAsking(null)
      setBusy(false)
    }
  }

  return (
    <div className="space-y-6">
      <h2 className="text-[1.625rem] leading-tight font-bold">Version {number}</h2>
      {!version.is_published && asking === null && (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() =>
              agent.draft !== null || hasUnsaved ? setAsking('restore') : onRestore(number)
            }
            className={BUTTON}
          >
            Revenir à cette version
          </button>
          <button type="button" onClick={() => setAsking('delete')} className={DANGER_BUTTON}>
            Supprimer
          </button>
        </div>
      )}
      {asking === 'restore' && (
        <ConfirmBox
          title={`Remplacer votre brouillon par la version ${number} ?`}
          confirmLabel="Remplacer"
          cancelLabel="Garder"
          onConfirm={() => onRestore(number)}
          onCancel={() => setAsking(null)}
        />
      )}
      {asking === 'delete' && (
        <ConfirmBox
          title={`Supprimer définitivement la version ${number} ?`}
          confirmLabel="Supprimer"
          cancelLabel="Garder"
          busy={busy}
          onConfirm={() => void remove()}
          onCancel={() => setAsking(null)}
        />
      )}
      {failure !== null && (
        <p role="alert" className="text-danger">
          {failure}
        </p>
      )}
      <Facts
        facts={[
          { term: 'Nom', value: version.name },
          { term: 'Description', value: version.description || 'Aucune' },
          {
            term: 'Modèle',
            value:
              version.default_model_id === null
                ? "Celui de l'organisation"
                : modelLabel(version.default_model_id),
          },
        ]}
      />
      <Part title="Bases">
        <ul className="space-y-1">
          {version.knowledge_bases.map((base) => (
            <li key={base.id} className={base.name === null ? 'text-muted' : 'wrap-anywhere'}>
              {base.name ?? (base.deleted ? 'base supprimée' : 'base non accessible')}
            </li>
          ))}
        </ul>
      </Part>
      {version.instructions !== '' && (
        <Part title="Instructions">
          <p className="leading-relaxed wrap-anywhere whitespace-pre-line">
            {version.instructions}
          </p>
        </Part>
      )}
      {version.suggested_questions.length > 0 && (
        <Part title="Questions suggérées">
          <ul className="space-y-1">
            {version.suggested_questions.map((question) => (
              <li key={question} className="wrap-anywhere">
                {question}
              </li>
            ))}
          </ul>
        </Part>
      )}
    </div>
  )
}

function Part({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h3 className="mb-1.5 font-semibold">{title}</h3>
      {children}
    </section>
  )
}
