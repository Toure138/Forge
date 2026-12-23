import type { OrganizationSummary } from '../../lib/api'
import { ROLE_LABELS } from '../../lib/roles'
import { FacedSelect } from '../layout/FacedSelect'
import { Icon } from '../layout/Icon'

interface Props {
  organizations: OrganizationSummary[]
  activeId: string
  onSwitch: (organizationId: string) => void
  disabled?: boolean
}

/** The active organization and my role in it, and the choice of another one. */
export function OrganizationSwitcher({ organizations, activeId, onSwitch, disabled = false }: Props) {
  const active = organizations.find((o) => o.id === activeId)
  return (
    <FacedSelect
      aria-label="Organisation"
      value={activeId}
      disabled={disabled}
      onChange={(e) => onSwitch(e.target.value)}
      className={`border border-edge ${disabled ? 'opacity-60' : 'hover:bg-control/50'}`}
      face={
        <div className="flex min-h-12 items-center justify-between gap-2 px-3 py-1.5">
          <div className="min-w-0">
            <p className="truncate font-semibold">{active?.name}</p>
            <p className="text-[0.8125rem] text-muted">
              {active !== undefined && ROLE_LABELS[active.role]}
            </p>
          </div>
          <Icon name="select" />
        </div>
      }
    >
      {organizations.map((o) => (
        <option key={o.id} value={o.id}>
          {o.name} ({ROLE_LABELS[o.role]})
        </option>
      ))}
    </FacedSelect>
  )
}
