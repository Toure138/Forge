import { useCallback, useEffect, useState } from 'react'
import type { DriveCallbackResult } from '../../lib/api'
import { DRIVE_RESULT_MESSAGES } from '../../lib/errors'

const PARAM = 'drive'

function isResult(value: string | null): value is DriveCallbackResult {
  return value !== null && Object.hasOwn(DRIVE_RESULT_MESSAGES, value)
}

function readResult(): DriveCallbackResult | null {
  const value = new URLSearchParams(window.location.search).get(PARAM)
  return isResult(value) ? value : null
}

/**
 * The result of the Drive authorization, given by the server in `?drive=` when the browser comes
 * back (spec 006): read once, then removed from the address, so that a reload does not show it
 * again. A closed list: any other value is removed and ignored.
 */
export function useDriveResult(): { result: DriveCallbackResult | null; clear: () => void } {
  const [result, setResult] = useState(readResult)

  useEffect(() => {
    const url = new URL(window.location.href)
    if (!url.searchParams.has(PARAM)) return
    url.searchParams.delete(PARAM)
    window.history.replaceState(window.history.state, '', url)
  }, [])

  const clear = useCallback(() => setResult(null), [])
  return { result, clear }
}
