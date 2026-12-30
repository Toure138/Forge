import { useState } from 'react'
import type { Owned } from '../../lib/agents'
import type { ActiveOrganization, WorkflowProposal } from '../../lib/api'
import { type Need, WorkflowDescribe } from './WorkflowDescribe'
import { WorkflowEditor } from './WorkflowEditor'
import { WorkflowExamples } from './WorkflowExamples'
import { WorkflowLaunch } from './WorkflowLaunch'
import { WorkflowRun } from './WorkflowRun'
import type { WorkflowExample } from './examples'
import { type RunToOpen, useWorkflowRun } from './useWorkflowRun'

/** `owner`: whose it is, as the list tells it (spec 020). */
type ToLaunch = { workflowId: string; owner: Owned }
type Place =
  /** What a new workflow starts from (spec 019). */
  | { screen: 'choose' }
  /** A need to describe (spec 021). */
  | { screen: 'describe'; need?: string }
  /** A new workflow; without an example nor a proposal, from scratch. */
  | { screen: 'create'; example?: WorkflowExample; proposal?: WorkflowProposal }
  | { screen: 'edit'; workflowId: string }
  /** `answers`: those already in a request to « Forge » (spec 040). */
  | ({ screen: 'launch'; answers?: readonly (string | null)[] } & ToLaunch)
/** `run`: one that waits for me (FR-18). */
export type WorkflowView = Place | ({ screen: 'run' } & ToLaunch & RunToOpen)

/** Only its owner opens the editor. */
const MINE: Owned = { is_owner: true, owner_name: null }

interface Props {
  organization: ActiveOrganization
  /** What was asked for in the list of agents. */
  initial: WorkflowView
  /** A workflow was created or changed: the list is to be read again. */
  onChanged: () => void
  /** Back to the list. */
  onClose: () => void
}

/**
 * One of my workflows (spec 018): its editor, its launch, from one to the other, then its run; or
 * one that I received (spec 020), without its editor. A new one starts from a need (spec 021) or
 * from the examples (spec 019).
 */
export function WorkflowScreen({ organization, initial, onChanged, onClose }: Props) {
  // Behind a run that is opened again: its launch, for « Lancer à nouveau ».
  const [view, setView] = useState<Place>(() =>
    initial.screen === 'run'
      ? { screen: 'launch', workflowId: initial.workflowId, owner: initial.owner }
      : initial,
  )
  const [toOpen] = useState(() => (initial.screen === 'run' ? initial : null))
  /** Kept while the proposal is read, and nowhere else (spec 021, FR-9, FR-27). */
  const [need, setNeed] = useState<Need>({
    text: (initial.screen === 'describe' ? initial.need : undefined) ?? '',
    modelId: null,
  })
  const { run, launch, forget, ...answers } = useWorkflowRun(organization.id, toOpen)

  const canManageSpending = organization.permissions.includes('spending:manage')

  if (run !== null) {
    return (
      <WorkflowRun
        organization={organization}
        run={run}
        {...answers}
        onRelaunch={forget}
        onClose={onClose}
      />
    )
  }
  if (view.screen === 'choose') {
    return (
      <WorkflowExamples
        onDescribe={() => setView({ screen: 'describe' })}
        onBlank={() => setView({ screen: 'create' })}
        onChoose={(example) => setView({ screen: 'create', example })}
        onBack={onClose}
      />
    )
  }
  if (view.screen === 'describe') {
    return (
      <WorkflowDescribe
        orgId={organization.id}
        need={need}
        canManageSpending={canManageSpending}
        onNeed={setNeed}
        onProposal={(proposal) => setView({ screen: 'create', proposal })}
        onExamples={() => setView({ screen: 'choose' })}
        onBlank={() => setView({ screen: 'create' })}
      />
    )
  }
  if (view.screen !== 'launch') {
    const proposal = view.screen === 'create' ? view.proposal : undefined
    return (
      <WorkflowEditor
        orgId={organization.id}
        access={{ mail: organization.mail_access, calendar: organization.calendar_access }}
        workflowId={view.screen === 'edit' ? view.workflowId : null}
        example={view.screen === 'create' ? view.example : undefined}
        proposal={proposal}
        onStart={() => setView({ screen: proposal ? 'describe' : 'choose' })}
        onChanged={onChanged}
        onLaunch={(workflowId) => setView({ screen: 'launch', workflowId, owner: MINE })}
        onClose={onClose}
      />
    )
  }
  return (
    <WorkflowLaunch
      orgId={organization.id}
      workflowId={view.workflowId}
      owner={view.owner}
      given={view.answers}
      canManageSpending={canManageSpending}
      onLaunch={(name, request) => launch(view.workflowId, name, request)}
      onEdit={() => setView({ screen: 'edit', workflowId: view.workflowId })}
      onClose={onClose}
    />
  )
}
