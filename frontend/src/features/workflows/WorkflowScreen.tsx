import { useState } from 'react'
import type { Owned } from '../../lib/agents'
import type { ActiveOrganization } from '../../lib/api'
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
  /** A new workflow; without an example, from scratch. */
  | { screen: 'create'; example?: WorkflowExample }
  | { screen: 'edit'; workflowId: string }
  | ({ screen: 'launch' } & ToLaunch)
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
 * one that I received (spec 020), without its editor. A new one starts from the examples (spec 019).
 */
export function WorkflowScreen({ organization, initial, onChanged, onClose }: Props) {
  // Behind a run that is opened again: its launch, for « Lancer à nouveau ».
  const [view, setView] = useState<Place>(() =>
    initial.screen === 'run'
      ? { screen: 'launch', workflowId: initial.workflowId, owner: initial.owner }
      : initial,
  )
  const [toOpen] = useState(() => (initial.screen === 'run' ? initial : null))
  const { run, launch, forget, ...answers } = useWorkflowRun(organization.id, toOpen)

  if (run !== null) {
    return (
      <WorkflowRun
        orgId={organization.id}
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
        onBlank={() => setView({ screen: 'create' })}
        onChoose={(example) => setView({ screen: 'create', example })}
        onBack={onClose}
      />
    )
  }
  if (view.screen !== 'launch') {
    return (
      <WorkflowEditor
        orgId={organization.id}
        workflowId={view.screen === 'edit' ? view.workflowId : null}
        example={view.screen === 'create' ? view.example : undefined}
        onExamples={() => setView({ screen: 'choose' })}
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
      canManageSpending={organization.permissions.includes('spending:manage')}
      onLaunch={(name, request) => launch(view.workflowId, name, request)}
      onEdit={() => setView({ screen: 'edit', workflowId: view.workflowId })}
      onClose={onClose}
    />
  )
}
