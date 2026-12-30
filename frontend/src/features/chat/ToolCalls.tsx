import type { ExternalArgument, MissionTool } from '../../lib/api'
import { ExternalArguments } from './ExternalCall'

/** An external tool, its server and its host (spec 044, FR-3). All of it is untrusted. */
export function ToolName({ tool: { server, host, name, kind } }: {
  tool: Omit<MissionTool, 'calls'>
}) {
  return (
    <div className="wrap-anywhere">
      <p className="font-semibold">
        {server} — {name}
      </p>
      <p className="text-sm break-all text-muted">
        {host} · {kind === 'action' ? 'Peut agir' : 'Lecture'}
      </p>
    </div>
  )
}

/** Every argument of every call, whole (FR-7, FR-9). */
export function ToolCalls({ calls }: { calls: readonly ExternalArgument[][] }) {
  return (
    <ol aria-label="Appels" className="space-y-3">
      {calls.map((args, place) => (
        <li key={place} className="space-y-1">
          {calls.length > 1 && <p className="text-sm text-muted">Appel {place + 1}</p>}
          <CallArguments args={args} />
        </li>
      ))}
    </ol>
  )
}

export function CallArguments({ args }: { args: ExternalArgument[] }) {
  return args.length === 0 ? <p>Sans paramètre</p> : <ExternalArguments args={args} />
}
