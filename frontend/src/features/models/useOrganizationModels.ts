import { useCallback, useEffect, useState } from 'react'
import {
  ApiError,
  type OrganizationModels,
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
}

/** Client-side mirror of FR-10 (the server stays the authority and re-checks). */
export type DraftProblem = 'none_allowed' | 'default_not_allowed'

function draftOf(data: OrganizationModels): Draft {
  return {
    allowed: new Set(data.models.filter((m) => m.allowed).map((m) => m.id)),
    defaultId: data.default_model_id,
  }
}

function codeOf(error: unknown): string {
  return error instanceof ApiError ? error.code : 'unknown'
}

function sameDraft(a: Draft, b: Draft): boolean {
  return (
    a.defaultId === b.defaultId &&
    a.allowed.size === b.allowed.size &&
    [...a.allowed].every((id) => b.allowed.has(id))
  )
}

/**
 * Catalog and model rules of the active organization (`models:read`), and their edition
 * (`models:manage`). A model may be allowed only if available, or if already allowed (it may stay
 * once unavailable, FR-24): the screen offers no other choice, the server decides (FR-11).
 */
export function useOrganizationModels(orgId: string) {
  const [state, setState] = useState<OrganizationModelsState>({ status: 'loading' })
  const [draft, setDraft] = useState<Draft | null>(null)
  const [saving, setSaving] = useState(false)
  /** A client check, or the code of a refused save (translated by the component). */
  const [problem, setProblem] = useState<DraftProblem | null>(null)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  const show = useCallback((data: OrganizationModels) => {
    setState({ status: 'ready', data })
    setDraft(draftOf(data))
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

  const toggle = (modelId: string) =>
    edit((d) => {
      const allowed = new Set(d.allowed)
      if (allowed.has(modelId)) allowed.delete(modelId)
      else allowed.add(modelId)
      return { ...d, allowed }
    })

  const setDefault = (modelId: string) => edit((d) => ({ ...d, defaultId: modelId }))

  const save = async () => {
    if (state.status !== 'ready' || draft === null) return
    if (draft.allowed.size === 0) return setProblem('none_allowed')
    if (!draft.allowed.has(draft.defaultId)) return setProblem('default_not_allowed')
    // Catalog order, the whole list (FR-10).
    const ids = state.data.models.filter((m) => draft.allowed.has(m.id)).map((m) => m.id)
    // Spec 004 (RP8, RP9): the permitted models received, sent back as they are, minus a model
    // removed from the allowed ones (it loses the permission, FR-53). Not edited here yet (T069).
    const confidentialIds = state.data.models
      .filter((m) => m.confidential && draft.allowed.has(m.id))
      .map((m) => m.id)
    setSaving(true)
    setSaveError(null)
    try {
      show(await updateOrganizationModels(orgId, ids, draft.defaultId, confidentialIds))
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

  return { state, draft, dirty, saving, problem, saveError, saved, toggle, setDefault, save }
}
