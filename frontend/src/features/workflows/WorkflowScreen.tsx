import { useState } from 'react'
import type { ActiveOrganization } from '../../lib/api'
import { WorkflowEditor } from './WorkflowEditor'
import { WorkflowLaunch } from './WorkflowLaunch'
import { WorkflowRun } from './WorkflowRun'
import { type RunToOpen, useWorkflowRun } from './useWorkflowRun'

type Place =
  /** Null: a new workflow. */
  { screen: 'edit'; workflowId: string | null } | { screen: 'launch'; workflowId: string }
/** `run`: one that waits for me (FR-18). */
export type WorkflowView = Place | ({ screen: 'run' } & RunToOpen)

interface Props {
  organization: ActiveOrganization
  /** What was asked for in the list of agents. */
  initial: WorkflowView
  /** A workflow was created or changed: the list is to be read again. */
  onChanged: () => void
  /** Back to the list. */
  onClose: () => void
}

/** One of my workflows (spec 018): its editor, its launch, from one to the other, then its run. */
export function WorkflowScreen({ organization, initial, onChanged, onClose }: Props) {
  // Behind a run that is opened again: its launch, for « Lancer à nouveau ».
  const [view, setView] = useState<Place>(() =>
    initial.screen === 'run' ? { screen: 'launch', workflowId: initial.workflowId } : initial,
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
  if (view.screen === 'edit') {
    return (
      <WorkflowEditor
        orgId={organization.id}
        workflowId={view.workflowId}
        onChanged={onChanged}
        onLaunch={(workflowId) => setView({ screen: 'launch', workflowId })}
        onClose={onClose}
      />
    )
  }
  return (
    <WorkflowLaunch
      orgId={organization.id}
      workflowId={view.workflowId}
      canManageSpending={organization.permissions.includes('spending:manage')}
      onLaunch={(name, request) => launch(view.workflowId, name, request)}
      onEdit={() => setView({ screen: 'edit', workflowId: view.workflowId })}
      onClose={onClose}
    />
  )
}
