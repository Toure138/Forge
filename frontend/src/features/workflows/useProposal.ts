import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ApiError,
  type ProposalModel,
  type ProposalRequest,
  type SpendingRefusal,
  type WorkflowProposal,
  getProposalOptions,
  requestProposal,
} from '../../lib/api'
import { codeOf } from '../agents/useConfiguredAgents'

export type OptionsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  /** `defaultModelId`: the organization's default, if it can be used here. */
  | { status: 'ready'; models: ProposalModel[]; defaultModelId: string | null }

/** Where my request is. A proposal is not a state: it opens the editor. */
export type RequestState =
  | { status: 'idle' }
  | { status: 'asking' }
  | { status: 'stopped' }
  | { status: 'refused'; code: string; spending?: SpendingRefusal | null }
  /** Written by a model: plain text. */
  | { status: 'precisions'; precisions: string[] }
  | { status: 'impossible'; reason: string }

/** After these, the models or the amounts shown are no longer the right ones. */
const OUTDATED: ReadonlySet<string> = new Set([
  'proposal_cost_changed',
  'model_not_allowed',
  'model_not_available',
])

/**
 * A request for a proposal (spec 021): one at a time, sent by `ask` alone. Stopping it, or leaving
 * the screen, closes the stream, which stops the calls on the server; what arrives after is
 * ignored. Nothing is kept.
 */
export function useProposal(orgId: string, onProposal: (proposal: WorkflowProposal) => void) {
  const [options, setOptions] = useState<OptionsState>({ status: 'loading' })
  const [version, setVersion] = useState(0)
  const [state, setState] = useState<RequestState>({ status: 'idle' })
  const stream = useRef<AbortController | null>(null)

  useEffect(() => {
    let mounted = true
    getProposalOptions(orgId).then(
      ({ models, default_model_id: defaultModelId }) =>
        mounted && setOptions({ status: 'ready', models, defaultModelId }),
      (error: unknown) => mounted && setOptions({ status: 'error', code: codeOf(error) }),
    )
    return () => {
      mounted = false
    }
  }, [orgId, version])
  const reload = useCallback(() => setVersion((v) => v + 1), [])

  const close = useCallback(() => {
    stream.current?.abort()
    stream.current = null
  }, [])
  useEffect(() => close, [close])

  const ask = useCallback(
    async (request: ProposalRequest) => {
      if (stream.current !== null) return
      const abort = new AbortController()
      stream.current = abort
      const isShown = () => stream.current === abort
      const end = (next: RequestState) => {
        if (!isShown()) return
        stream.current = null
        setState(next)
        if (next.status === 'refused' && OUTDATED.has(next.code)) reload()
      }
      setState({ status: 'asking' })
      let open = false
      try {
        for await (const ev of requestProposal(orgId, request, abort.signal)) {
          if (!isShown()) return
          open = true
          if (ev.type === 'error') return end({ status: 'refused', code: ev.code })
          if (ev.type !== 'final') continue
          const { type: _, ...final } = ev
          if (final.outcome === 'precisions') {
            return end({ status: 'precisions', precisions: final.precisions })
          }
          if (final.outcome === 'impossible') {
            return end({ status: 'impossible', reason: final.reason })
          }
          end({ status: 'idle' })
          return onProposal(final)
        }
        end({ status: 'refused', code: 'agent_error' })
      } catch (error) {
        if (error instanceof ApiError) {
          end({ status: 'refused', code: error.code, spending: error.spending })
        } else {
          // Cut once open: a model was perhaps called, and the message says that it is counted.
          end({ status: 'refused', code: open ? 'agent_error' : 'network_error' })
        }
      }
    },
    [onProposal, orgId, reload],
  )

  const stop = useCallback(() => {
    if (stream.current === null) return
    close()
    setState({ status: 'stopped' })
  }, [close])

  return { options, reload, state, ask, stop }
}
