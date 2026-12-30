import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  type ModelRanks,
  type OrganizationModels,
  type Strength,
  getOrganizationModels,
  updateOrganizationModels,
} from '../../lib/api'

export type OrganizationModelsState =
  | { status: 'loading' }
  | { status: 'error'; code: string }
  | { status: 'ready'; data: OrganizationModels }

/** The rules being edited: sent whole by « Enregistrer » (FR-10, one operation). */
export interface Draft {
  allowed: ReadonlySet<string>
  defaultId: string
  /**
   * Spec 004 (FR-53, FR-71): the models permitted for confidential knowledge bases, always a
   * subset of `allowed` (a model removed from the allowed ones leaves it, RP8).
   */
  confidential: ReadonlySet<string>
  /** Spec 038 (FR-6): among `allowed` too; null: the default model. */
  ranks: ModelRanks
}

export const STRENGTHS: readonly Strength[] = ['fast', 'balanced', 'strong']

/** Client-side mirror of FR-10 (the server stays the authority and re-checks). */
export type DraftProblem = 'none_allowed' | 'default_not_allowed'

function draftOf(data: OrganizationModels): Draft {
  return {
    allowed: new Set(data.models.filter((m) => m.allowed).map((m) => m.id)),
    defaultId: data.default_model_id,
    confidential: new Set(data.models.filter((m) => m.allowed && m.confidential).map((m) => m.id)),
    ranks: data.ranks,
  }
}

/** Whether the data sent to `model` stays on the platform (FR-53: permitted without warning). */
function staysOnPlatform(data: OrganizationModels, modelId: string): boolean {
  return data.models.some((m) => m.id === modelId && m.data_destination === 'platform')
}

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

function sameSet(a: ReadonlySet<string>, b: ReadonlySet<string>): boolean {
  return a.size === b.size && [...a].every((id) => b.has(id))
}

function sameDraft(a: Draft, b: Draft): boolean {
  return (
    a.defaultId === b.defaultId &&
    sameSet(a.allowed, b.allowed) &&
    sameSet(a.confidential, b.confidential) &&
    STRENGTHS.every((strength) => a.ranks[strength] === b.ranks[strength])
  )
}

/**
 * Catalog and model rules of the active organization (`models:read`), and their edition
 * (`models:manage`). A model may be allowed only if available, or if already allowed (it may stay
 * once unavailable, FR-24): the screen offers no other choice, the server decides (FR-11).
 *
 * Spec 004 (FR-71, AC-67): an allowed model may be permitted for confidential knowledge bases.
 * Permitting a model whose data leaves the platform waits for a confirmed warning (`pending`);
 * a model newly allowed whose data stays on the platform is permitted at once (plan, RP8: the
 * server never adds a model to the list, the screen pre-checks it).
 */
export function useOrganizationModels(orgId: string) {
  const [state, setState] = useState<OrganizationModelsState>({ status: 'loading' })
  const [draft, setDraft] = useState<Draft | null>(null)
  const [saving, setSaving] = useState(false)
  /** A client check, or the code of a refused save (translated by the component). */
  const [problem, setProblem] = useState<DraftProblem | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  /** The model whose permission for confidential bases waits for the warning to be confirmed. */
  const [pending, setPending] = useState<string | null>(null)

  const show = useCallback((data: OrganizationModels) => {
    setState({ status: 'ready', data })
    setDraft(draftOf(data))
    setPending(null)
  }, [])

  const load = useCallback(
    () =>
      getOrganizationModels(orgId).then(show, (error: unknown) =>
        setState({ status: 'error', code: codeOf(error) }),
      ),
    [orgId, show],
  )

  useEffect(() => {
    let mounted = true
    getOrganizationModels(orgId)
      .then((data) => mounted && show(data))
      .catch((error: unknown) => mounted && setState({ status: 'error', code: codeOf(error) }))
    return () => {
      mounted = false
    }
  }, [orgId, show])

  const edit = (fn: (d: Draft) => Draft) => {
    setDraft((d) => (d === null ? d : fn(d)))
    setProblem(null)
    setSaveError(null)
    setSaved(false)
  }

  const toggle = (modelId: string) => {
    if (state.status !== 'ready') return
    const local = staysOnPlatform(state.data, modelId)
    // Its box goes away, and its warning with it.
    if (pending === modelId) setPending(null)
    edit((d) => {
      const allowed = new Set(d.allowed)
      const confidential = new Set(d.confidential)
      const ranks = { ...d.ranks }
      if (allowed.has(modelId)) {
        allowed.delete(modelId)
        confidential.delete(modelId)
        for (const strength of STRENGTHS) if (ranks[strength] === modelId) ranks[strength] = null
      } else {
        allowed.add(modelId)
        if (local) confidential.add(modelId)
      }
      return { ...d, allowed, confidential, ranks }
    })
  }

  const setDefault = (modelId: string) => edit((d) => ({ ...d, defaultId: modelId }))

  const setRank = (strength: Strength, modelId: string | null) =>
    edit((d) => ({ ...d, ranks: { ...d.ranks, [strength]: modelId } }))

  const permit = (modelId: string) =>
    edit((d) => {
      if (!d.allowed.has(modelId)) return d
      const confidential = new Set(d.confidential)
      confidential.add(modelId)
      return { ...d, confidential }
    })

  /** The box of an allowed model: withdraw, permit, or ask for the warning first. */
  const toggleConfidential = (modelId: string) => {
    if (state.status !== 'ready' || draft === null || !draft.allowed.has(modelId)) return
    if (draft.confidential.has(modelId)) {
      setPending(null)
      edit((d) => {
        const confidential = new Set(d.confidential)
        confidential.delete(modelId)
        return { ...d, confidential }
      })
    } else if (staysOnPlatform(state.data, modelId)) {
      setPending(null)
      permit(modelId)
    } else {
      setPending(modelId)
    }
  }

  const confirmConfidential = () => {
    if (pending === null) return
    setPending(null)
    permit(pending)
  }

  const cancelConfidential = () => setPending(null)

  const save = async () => {
    if (state.status !== 'ready' || draft === null) return
    if (draft.allowed.size === 0) return setProblem('none_allowed')
    if (!draft.allowed.has(draft.defaultId)) return setProblem('default_not_allowed')
    // Catalog order, the whole list (FR-10).
    const ids = state.data.models.filter((m) => draft.allowed.has(m.id)).map((m) => m.id)
    // Spec 004 (RP8): the permitted models, catalog order, allowed ones only (the body is the
    // authority: a model removed from the allowed ones leaves this list, FR-53).
    const confidentialIds = state.data.models
      .filter((m) => draft.confidential.has(m.id) && draft.allowed.has(m.id))
      .map((m) => m.id)
    // An unconfirmed permission is not sent.
    setPending(null)
    setSaving(true)
    setSaveError(null)
    try {
      show(
        await updateOrganizationModels(orgId, ids, draft.defaultId, confidentialIds, draft.ranks),
      )
      setSaved(true)
    } catch (error) {
      setSaveError(codeOf(error))
      // A model became unavailable since the screen was loaded: show the server's states.
      if (error instanceof ApiError && error.code === 'model_not_available') await load()
    } finally {
      setSaving(false)
    }
  }

  const dirty =
    state.status === 'ready' && draft !== null && !sameDraft(draft, draftOf(state.data))

  return {
    state,
    draft,
    dirty,
    saving,
    problem,
    saveError,
    saved,
    pending,
    toggle,
    setDefault,
    setRank,
    toggleConfidential,
    confirmConfidential,
    cancelConfidential,
    save,
  }
}
