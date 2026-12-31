import type { ActiveOrganization } from '../../lib/api'
import { PageHeader, PageTitle } from '../layout/PageHeader'
import { Loaded } from './Loaded'
import { MySpending } from './MySpending'
import { PeopleSpending } from './PeopleSpending'
import { SpendingLimits } from './SpendingLimits'
import { UsageByMode } from './UsageByMode'
import { useSpending } from './useSpending'

/**
 * The « Dépenses » tab (spec 013, `spending:read_own`): my own spending of the month, then, for
 * whoever sets the limits (`spending:manage`), those limits and what each person spent.
 */
export function SpendingPanel({ organization }: { organization: ActiveOrganization }) {
  const canManage = organization.permissions.includes('spending:manage')
  const spending = useSpending(organization.id, canManage)

  return (
    <div className="flex h-full flex-col">
      <PageHeader>
        <PageTitle title="Dépenses" organization={organization.name} />
      </PageHeader>
      {/* `relative`: a hidden text must scroll with this part, not with the page. */}
      <div className="relative min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-5xl space-y-12 p-4 pb-12 split:p-7">
          <MySpending
            state={spending.mine}
            usesWorkflows={organization.permissions.includes('workflows:use')}
            onRetry={() => void spending.retryMine()}
          />
          {canManage && (
            <Loaded state={spending.overview} onRetry={() => void spending.retryOverview()}>
              {(overview) => (
                <>
                  <SpendingLimits
                    limits={overview.limits}
                    capUsd={overview.organization_cap_usd}
                    onSave={spending.saveLimits}
                  />
                  <PeopleSpending overview={overview} onSaveLimit={spending.saveMemberLimit} />
                </>
              )}
            </Loaded>
          )}
          {canManage && <UsageByMode orgId={organization.id} />}
        </div>
      </div>
    </div>
  )
}
