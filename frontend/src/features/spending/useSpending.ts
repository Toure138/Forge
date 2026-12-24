import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  type MySpending,
  type SpendingLimits,
  type SpendingOverview,
  getMySpending,
  getSpending,
  setMemberSpendingLimit,
  updateSpendingLimits,
} from '../../lib/api'

export type Loadable<T> =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; value: T }

/** The code of a refusal, null when it is done. */
export type Outcome = string | null

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

async function load<T>(answer: Promise<T>): Promise<Loadable<T>> {
  try {
    return { status: 'ready', value: await answer }
  } catch (error) {
    return { status: 'error', code: codeOf(error) }
  }
}

/**
 * The spending of the month in the active organization (spec 013): mine, and with `canManage`
 * (`spending:manage`) that of everyone, which is never asked for otherwise. After a change, what
 * it may have changed is read again: nothing is worked out here.
 */
export function useSpending(orgId: string, canManage: boolean) {
  const [mine, setMine] = useState<Loadable<MySpending>>({ status: 'loading' })
  const [overview, setOverview] = useState<Loadable<SpendingOverview>>({ status: 'loading' })

  useEffect(() => {
    let mounted = true
    void load(getMySpending(orgId)).then((next) => mounted && setMine(next))
    if (canManage) void load(getSpending(orgId)).then((next) => mounted && setOverview(next))
    return () => {
      mounted = false
    }
  }, [orgId, canManage])

  const retryMine = useCallback(async () => {
    setMine({ status: 'loading' })
    setMine(await load(getMySpending(orgId)))
  }, [orgId])

  const retryOverview = useCallback(async () => {
    setOverview({ status: 'loading' })
    setOverview(await load(getSpending(orgId)))
  }, [orgId])

  /** After a refusal: what is on screen was out of date. It stays there if this fails too. */
  const refreshOverview = useCallback(async () => {
    const next = await load(getSpending(orgId))
    if (next.status === 'ready') setOverview(next)
  }, [orgId])

  const saveLimits = useCallback(
    async (limits: SpendingLimits): Promise<Outcome> => {
      try {
        setOverview({ status: 'ready', value: await updateSpendingLimits(orgId, limits) })
      } catch (error) {
        const code = codeOf(error)
        // The cap may have been lowered since: the screen must tell the one that applies.
        if (code === 'limit_above_platform_cap') await refreshOverview()
        return code
      }
      void load(getMySpending(orgId)).then(setMine)
      return null
    },
    [orgId, refreshOverview],
  )

  const saveMemberLimit = useCallback(
    async (userId: string, limitUsd: number | null): Promise<Outcome> => {
      try {
        await setMemberSpendingLimit(orgId, userId, limitUsd)
      } catch (error) {
        const code = codeOf(error)
        if (code === 'limit_above_platform_cap' || code === 'not_found') await refreshOverview()
        return code
      }
      void load(getMySpending(orgId)).then(setMine)
      setOverview(await load(getSpending(orgId)))
      return null
    },
    [orgId, refreshOverview],
  )

  return { mine, overview, retryMine, retryOverview, saveLimits, saveMemberLimit }
}
