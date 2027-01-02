import { useEffect, useState } from 'react'
import { type ConfiguredAgentDetail, getConfiguredAgent } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import { Icon } from '../layout/Icon'
import { PageHeader } from '../layout/PageHeader'
import { AgentForm } from './AgentForm'
import { ROUND_BUTTON } from './styles'
import { codeOf } from './useConfiguredAgents'

type Loaded =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; agent: ConfiguredAgentDetail | null }

interface Props {
  orgId: string
  /** Null: a new agent. */
  agentId: string | null
  /** What a new one starts with (spec 040): the person reads it again. */
  instructions?: string
  ownerName: string
  /** Mine in the organization: what a trial may do. */
  permissions: readonly string[]
  /** An agent was created, changed or shared: the lists are to be read again. */
  onChanged: () => void
  /** Back to the lists, with what was just done if it is worth telling. */
  onClose: (message?: string) => void
  onChat: (agentId: string) => void
}

/** The form of a new agent, or of one of mine once its configuration is read (its owner only). */
export function AgentEditor({
  orgId,
  agentId,
  instructions,
  ownerName,
  permissions,
  onChanged,
  onClose,
  onChat,
}: Props) {
  const [loaded, setLoaded] = useState<Loaded>(
    agentId === null ? { status: 'ready', agent: null } : { status: 'loading' },
  )

  useEffect(() => {
    if (agentId === null) return
    let mounted = true
    getConfiguredAgent(orgId, agentId).then(
      (agent) => mounted && setLoaded({ status: 'ready', agent }),
      (error: unknown) => mounted && setLoaded({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, agentId])

  if (loaded.status === 'ready') {
    return (
      <AgentForm
        orgId={orgId}
        agent={loaded.agent}
        instructions={instructions}
        ownerName={ownerName}
        permissions={permissions}
        onChanged={onChanged}
        onClose={onClose}
        onChat={onChat}
      />
    )
  }
  return (
    <div className="flex h-full flex-col">
      <PageHeader>
        <button
          type="button"
          aria-label="Retour aux assistants"
          onClick={() => onClose()}
          className={ROUND_BUTTON}
        >
          <Icon name="back" />
        </button>
        <h1 className="text-xl font-bold">Assistant</h1>
      </PageHeader>
      <div className="mx-auto w-full max-w-180 px-4 py-6 split:px-7">
        {loaded.status === 'loading' ? (
          <p className="text-muted">Chargement de l'assistant…</p>
        ) : (
          <p role="alert" className="text-danger">
            {messageFor(loaded.code)}
          </p>
        )}
      </div>
    </div>
  )
}
