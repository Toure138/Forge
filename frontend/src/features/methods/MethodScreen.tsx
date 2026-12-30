import { useState } from 'react'
import type { Owned } from '../../lib/agents'
import type { ActiveOrganization } from '../../lib/api'
import { MethodEditor, type MethodSource } from './MethodEditor'
import { MethodLaunch } from './MethodLaunch'

/** The editor of a method, or its launch; `owner`: whose it is, as the list tells it. */
export type MethodView =
  | { screen: 'edit'; source: MethodSource }
  /** `answers`: those already in a request to « Forge » (spec 040). */
  | { screen: 'launch'; methodId: string; owner: Owned; answers?: readonly (string | null)[] }

/** Only its owner opens the editor. */
const MINE: Owned = { is_owner: true, owner_name: null }

interface Props {
  organization: ActiveOrganization
  initial: MethodView
  /** A method was created or changed: the list is to be read again. */
  onChanged: () => void
  onLaunched: (conversationId: string) => void
  onClose: () => void
}

/** One of my methods (spec 039): its editor and its launch, from one to the other; or the launch of
 * one that I received. */
export function MethodScreen({ organization, initial, onChanged, onLaunched, onClose }: Props) {
  const [view, setView] = useState(initial)
  const shared = {
    orgId: organization.id,
    canManageSpending: organization.permissions.includes('spending:manage'),
    onClose,
  }
  if (view.screen === 'edit') {
    return (
      <MethodEditor
        {...shared}
        source={view.source}
        onChanged={onChanged}
        onLaunch={(methodId) => setView({ screen: 'launch', methodId, owner: MINE })}
      />
    )
  }
  const { methodId } = view
  return (
    <MethodLaunch
      {...shared}
      methodId={methodId}
      owner={view.owner}
      given={view.answers}
      onLaunched={onLaunched}
      onEdit={() => setView({ screen: 'edit', source: { methodId } })}
    />
  )
}
