import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type CorrectedEmail,
  type EmailBatch,
  confirmMissionEmails,
  correctMissionEmail,
  getMissionEmails,
  removeMissionEmail,
  sendNextMissionEmail,
  stopMissionEmails,
} from '../../lib/api'
import { errorMessage } from '../../lib/errors'

const BUSY_EVERY_MS = 2_000

/**
 * What was on the screen stays there once Forge erased it: whoever has to look for an uncertain
 * message in Gmail needs to know which one it is. Nothing of it outlives this page.
 */
function withKnown(next: EmailBatch, known: EmailBatch | null): EmailBatch {
  if (known === null) return next
  const emails = next.emails.map((email) => {
    const before = email.to === null ? known.emails.find(({ n }) => n === email.n) : undefined
    return before === undefined
      ? email
      : { ...before, state: email.state, flags: email.flags }
  })
  return { ...next, emails, aside: next.aside.length > 0 ? next.aside : known.aside }
}

export type MissionEmails = ReturnType<typeof useMissionEmails>

/**
 * The emails that a Mission prepared (spec 041, FR-8 to FR-14). Once confirmed, this page asks for
 * each one in turn: closing it stops the sending, and « Continuer » goes on from where it is. Every
 * answer is the whole batch, as the server has it. `byRule` (spec 045): the batch that the person
 * approved in advance, that leaves as soon as it is read.
 */
export function useMissionEmails(orgId: string, missionId: string, byRule = false) {
  /** `undefined` until read; null: this Mission has none, or no longer. */
  const [batch, setBatch] = useState<EmailBatch | null | undefined>(undefined)
  const [error, setError] = useState<string | null>(null)
  const [isBusy, setBusy] = useState(false)
  const [isSending, setSending] = useState(false)
  const busy = useRef(false)
  const sending = useRef(false)
  const alive = useRef(true)

  const show = useCallback((next: EmailBatch) => {
    if (alive.current) setBatch((known) => withKnown(next, known ?? null))
  }, [])

  const unread = useCallback((failure: unknown) => {
    if (!alive.current) return
    if (failure instanceof ApiError && failure.status === 404) setBatch((known) => known ?? null)
    else setError(errorMessage(failure))
  }, [])

  const reload = useCallback(async (): Promise<EmailBatch | null> => {
    try {
      const read = await getMissionEmails(orgId, missionId, byRule)
      show(read)
      return read
    } catch (failure) {
      unread(failure)
      return null
    }
  }, [orgId, missionId, byRule, show, unread])

  /** One email after the other, until the server says that nothing leaves any more. */
  const send = useCallback(async () => {
    if (sending.current) return
    sending.current = true
    setSending(true)
    setError(null)
    try {
      let status: EmailBatch['status'] = 'sending'
      while (status === 'sending' && alive.current) {
        try {
          const next = await sendNextMissionEmail(orgId, missionId, byRule)
          show(next)
          status = next.status
        } catch (failure) {
          const code = failure instanceof ApiError ? failure.code : null
          if (code === 'emails_busy') {
            // Another tab sends it: its result is read, and nothing is asked twice.
            await new Promise((done) => setTimeout(done, BUSY_EVERY_MS))
            if (!alive.current) return
          } else if (code !== 'emails_over') {
            if (alive.current) setError(errorMessage(failure))
            await reload()
            return
          }
          const read = await reload()
          if (read === null) return
          status = read.status
        }
      }
    } finally {
      sending.current = false
      if (alive.current) setSending(false)
    }
  }, [orgId, missionId, byRule, show, reload])

  useEffect(() => {
    alive.current = true
    let isCurrent = true
    getMissionEmails(orgId, missionId, byRule).then((read) => {
      if (!isCurrent) return
      show(read)
      if (byRule && read.status === 'sending') void send()
    }, unread)
    return () => {
      isCurrent = false
      alive.current = false
    }
  }, [orgId, missionId, byRule, show, unread, send])

  /** One change at a time; true once the server made it. A refusal shows what is there now. */
  const change = async (ask: () => Promise<EmailBatch>): Promise<boolean> => {
    if (busy.current) return false
    busy.current = true
    setBusy(true)
    setError(null)
    try {
      show(await ask())
      return true
    } catch (failure) {
      if (alive.current) setError(errorMessage(failure))
      if (failure instanceof ApiError && failure.status !== 422) await reload()
      return false
    } finally {
      busy.current = false
      if (alive.current) setBusy(false)
    }
  }

  const version = batch?.version ?? 0
  return {
    batch,
    error,
    isBusy,
    isSending,
    reload,
    correct: (n: number, email: CorrectedEmail) =>
      change(() => correctMissionEmail(orgId, missionId, n, version, email)),
    remove: (n: number) => change(() => removeMissionEmail(orgId, missionId, n, version)),
    confirm: async (copyToMe: boolean) => {
      const confirmed = await change(() =>
        confirmMissionEmails(orgId, missionId, version, copyToMe),
      )
      if (confirmed) void send()
      return confirmed
    },
    resume: () => void send(),
    stop: () => change(() => stopMissionEmails(orgId, missionId, byRule)),
  }
}
