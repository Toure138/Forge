import { useState } from 'react'
import type { ActiveOrganization } from '../../lib/api'
import { WorkflowEditor } from './WorkflowEditor'
import { WorkflowLaunch } from './WorkflowLaunch'
import { WorkflowRun } from './WorkflowRun'
import { useWorkflowRun } from './useWorkflowRun'

export type WorkflowView =
  /** Null: a new workflow. */
  { screen: 'edit'; workflowId: string | null } | { screen: 'launch'; workflowId: string }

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
  const [view, setView] = useState(initial)
  const { run, launch } = useWorkflowRun(organization.id)

  if (run !== null) return <WorkflowRun run={run} onClose={onClose} />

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
