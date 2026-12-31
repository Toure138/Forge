import { useEffect, useId, useRef, useState } from 'react'
import type { DataDestination, OrganizationModel, ProviderState, Strength } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import {
  CAPABILITY_LABELS,
  DESTINATION_SENTENCES,
  PROVIDER_LABELS,
  STATUS_LABELS,
  formatContextWindow,
  formatCost,
} from '../../lib/models'
import { STRENGTH_LABELS } from '../../lib/choice'
import { MoreAbout } from '../layout/MoreAbout'
import { type Draft, type DraftProblem, STRENGTHS, useOrganizationModels } from './useOrganizationModels'
import { BADGE, CONFIRM_BUTTON, MAIN_BUTTON, SMALL_BUTTON } from '../agents/styles'

const cell = 'px-3 py-2.5 text-left align-top'
const choiceCell = 'px-2 py-2.5 text-center align-top'
const box = 'size-4.5 cursor-pointer disabled:cursor-default pointer-coarse:size-6'

const PROBLEMS: Readonly<Record<DraftProblem, string>> = {
  none_allowed: 'Autorisez au moins un modèle.',
  default_not_allowed: 'Choisissez le modèle par défaut parmi les modèles autorisés.',
}

/** Who receives the data of a model whose data leaves the platform (spec 004, FR-71). */
const RECIPIENTS: Readonly<Record<Exclude<DataDestination, 'platform'>, string>> = {
  anthropic: 'Anthropic',
  google: 'Google',
  openai: 'OpenAI',
}

/**
 * Models screen of the active organization (FR-31, `models:manage`): the whole catalog with each
 * model's state, provider, capabilities, context, cost and data destination; allow / remove,
 * choose the default, anomalies (FR-24); the providers' state, never any part of a key (AC-31).
 * « Enregistrer » sends the whole rules in one PUT. The server stays the authority.
 *
 * Spec 004 (FR-71, AC-67): « Permis pour les bases confidentielles », a box per allowed model;
 * permitting a model whose data leaves the platform shows a warning first.
 */
export function ModelsPanel({ orgId }: { orgId: string }) {
  const {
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
  } = useOrganizationModels(orgId)
  const radioGroup = useId()
  // The boxes of the confidential column, to give the focus back after the warning.
  const boxes = useRef(new Map<string, HTMLInputElement>())
  const pendingModel =
    state.status === 'ready' && pending !== null
      ? state.data.models.find((m) => m.id === pending)
      : undefined
  const [showsWithdrawn, setShowsWithdrawn] = useState(false)
  const models = state.status === 'ready' ? state.data.models : []
  /** Withdrawn and allowed by nobody: nothing to decide (spec 046, FR-11). An allowed one is shown. */
  const isHidden = (model: OrganizationModel) => model.status === 'retired' && !model.allowed
  const withdrawn = models.filter(isHidden).length
  const shown = showsWithdrawn ? models : models.filter((model) => !isHidden(model))
  const closeWarning = (confirm: boolean) => {
    const modelId = pending
    if (confirm) confirmConfidential()
    else cancelConfidential()
    if (modelId !== null) boxes.current.get(modelId)?.focus()
  }

  return (
    <section className="space-y-4">
      {state.status === 'loading' && (
        <p className="text-sm text-muted">Chargement des modèles…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-danger">
          {messageFor(state.code)}
        </p>
      )}
      {state.status === 'ready' && draft !== null && (
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault()
            void save()
          }}
        >
          <div className="overflow-x-auto">
            <table aria-label="Catalogue des modèles" className="w-full text-sm">
              <thead className="border-b border-line text-muted">
                <tr>
                  <th className={cell}>Modèle</th>
                  <th className={`${cell} max-split:hidden`}>Coût indicatif</th>
                  <th className={choiceCell}>Autorisé</th>
                  <th className={choiceCell}>Par défaut</th>
                  <th className={`${choiceCell} max-w-32`}>
                    <span className="max-split:sr-only">Permis pour les bases confidentielles</span>
                    <span aria-hidden="true" className="split:hidden">
                      Confid.
                    </span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {shown.map((model) => (
                  <ModelRow
                    key={model.id}
                    model={model}
                    draft={draft}
                    radioGroup={radioGroup}
                    disabled={saving}
                    onToggle={() => toggle(model.id)}
                    onDefault={() => setDefault(model.id)}
                    onConfidential={() => toggleConfidential(model.id)}
                    confidentialRef={(element) => {
                      if (element === null) boxes.current.delete(model.id)
                      else boxes.current.set(model.id, element)
                    }}
                  />
                ))}
              </tbody>
            </table>
          </div>
          {withdrawn > 0 && (
            <button
              type="button"
              aria-expanded={showsWithdrawn}
              onClick={() => setShowsWithdrawn(!showsWithdrawn)}
              className={SMALL_BUTTON}
            >
              {showsWithdrawn ? 'Masquer les modèles retirés' : `Afficher les modèles retirés (${withdrawn})`}
            </button>
          )}
          {pendingModel !== undefined && pendingModel.data_destination !== 'platform' && (
            <ConfidentialWarning
              name={pendingModel.display_name}
              recipient={RECIPIENTS[pendingModel.data_destination]}
              disabled={saving}
              onConfirm={() => closeWarning(true)}
              onCancel={() => closeWarning(false)}
            />
          )}
          <Ranks models={state.data.models} draft={draft} disabled={saving} onChange={setRank} />
          {problem !== null && (
            <p role="alert" className="text-sm text-danger">
              {PROBLEMS[problem]}
            </p>
          )}
          {saveError !== null && (
            <p role="alert" className="text-sm text-danger">
              {messageFor(saveError)}
            </p>
          )}
          {saved && (
            <p role="status" className="text-sm text-ok">
              Règles enregistrées.
            </p>
          )}
          {/* In sight whatever the length of the catalog. */}
          <div className="sticky -bottom-4 z-10 -mx-4 flex justify-end border-t border-line bg-page px-4 py-3 split:-bottom-7">
            <button type="submit" disabled={!dirty || saving} className={MAIN_BUTTON}>
              Enregistrer
            </button>
          </div>
        </form>
      )}
      {state.status === 'ready' && <Providers providers={state.data.providers} />}
    </section>
  )
}

/**
 * The model of each strength (spec 038, FR-6), among the allowed ones. None: the default model. One
 * that became unavailable stays shown, as its row does: the choice falls back on the default.
 */
function Ranks({
  models,
  draft,
  disabled,
  onChange,
}: {
  models: readonly OrganizationModel[]
  draft: Draft
  disabled: boolean
  onChange: (strength: Strength, modelId: string | null) => void
}) {
  const allowed = models.filter((model) => draft.allowed.has(model.id))
  return (
    <fieldset disabled={disabled} className="space-y-2">
      <legend className="pt-2 font-semibold">Choix automatique</legend>
      <div className="flex flex-wrap gap-4">
        {STRENGTHS.map((strength) => (
          <label key={strength} className="min-w-0 text-sm">
            <span className="block text-muted">{STRENGTH_LABELS[strength]}</span>
            <select
              value={draft.ranks[strength] ?? ''}
              onChange={(e) => onChange(strength, e.target.value || null)}
              className="mt-1 min-h-11 w-full max-w-64 cursor-pointer rounded-lg border border-edge bg-page px-2"
            >
              <option value="">Modèle par défaut</option>
              {allowed.map((model) => (
                <option key={model.id} value={model.id}>
                  {model.status === 'available'
                    ? model.display_name
                    : `${model.display_name} (indisponible)`}
                </option>
              ))}
            </select>
          </label>
        ))}
      </div>
      <MoreAbout about="le choix automatique">
        <p>Rapide : lire une demande pour choisir comment y répondre.</p>
        <p>Équilibré : répondre, et la plupart des étapes d'une Mission.</p>
        <p>Fort : préparer un plan, comparer, refaire une étape ratée.</p>
      </MoreAbout>
    </fieldset>
  )
}

function ModelRow({
  model,
  draft,
  radioGroup,
  disabled,
  onToggle,
  onDefault,
  onConfidential,
  confidentialRef,
}: {
  model: OrganizationModel
  draft: Draft
  radioGroup: string
  disabled: boolean
  onToggle: () => void
  onDefault: () => void
  onConfidential: () => void
  confidentialRef: (element: HTMLInputElement | null) => void
}) {
  const name = model.display_name
  const available = model.status === 'available'
  const allowed = draft.allowed.has(model.id)
  // Anomaly (FR-24), from the server's rules: allowed but no longer available.
  const anomaly = model.allowed && !available

  return (
    <tr className="border-b border-line">
      <td className={cell}>
        <div className="font-medium">{name}</div>
        <div className="text-muted">
          {PROVIDER_LABELS[model.provider]}
          {' · '}
          <span className={available ? undefined : 'text-warn'}>{STATUS_LABELS[model.status]}</span>
        </div>
        <div className="text-muted split:hidden">{formatCost(model)}</div>
        {anomaly && (
          <div className={`${BADGE} mt-1 text-warn max-split:whitespace-normal`}>
            {model.is_default
              ? 'Autorisé mais indisponible, modèle par défaut'
              : 'Autorisé mais indisponible'}
          </div>
        )}
        <details className="text-muted">
          <summary className="w-fit cursor-pointer underline underline-offset-3 pointer-coarse:py-3">
            Détails<span className="sr-only"> : {name}</span>
          </summary>
          <div className="space-y-0.5 pt-1">
            <p>{model.description}</p>
            <p>{model.capabilities.map((c) => CAPABILITY_LABELS[c]).join(', ')}</p>
            <p>{formatContextWindow(model.context_window)}</p>
            <p>{DESTINATION_SENTENCES[model.data_destination]}</p>
          </div>
        </details>
      </td>
      <td className={`${cell} text-muted max-split:hidden`}>{formatCost(model)}</td>
      <td className={choiceCell}>
        <input
          type="checkbox"
          aria-label={`Autoriser ${name}`}
          checked={allowed}
          // Only an available model may be allowed (FR-11); an allowed one may always be removed.
          disabled={disabled || (!available && !model.allowed)}
          onChange={onToggle}
          className={box}
        />
      </td>
      <td className={choiceCell}>
        {allowed && (
          <input
            type="radio"
            name={radioGroup}
            aria-label={`Modèle par défaut : ${name}`}
            checked={draft.defaultId === model.id}
            // A new default must be available; the current one may stay (FR-24).
            disabled={disabled || (!available && !model.is_default)}
            onChange={onDefault}
            className={box}
          />
        )}
      </td>
      <td className={choiceCell}>
        {/* Spec 004 (FR-71): an allowed model only; it leaves the list with the allowed ones. */}
        {allowed && (
          <input
            ref={confidentialRef}
            type="checkbox"
            aria-label={`Permettre ${name} pour les bases confidentielles`}
            checked={draft.confidential.has(model.id)}
            disabled={disabled}
            onChange={onConfidential}
            className={box}
          />
        )}
      </td>
    </tr>
  )
}

/**
 * FR-71, AC-67: before a model whose data leaves the platform is permitted for confidential
 * bases, say where their passages will go. Nothing changes until « Permettre » is chosen.
 */
function ConfidentialWarning({
  name,
  recipient,
  disabled,
  onConfirm,
  onCancel,
}: {
  name: string
  recipient: string
  disabled: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const textId = useId()
  const dialog = useRef<HTMLDivElement>(null)
  useEffect(() => dialog.current?.focus(), [name])
  return (
    <div
      ref={dialog}
      role="alertdialog"
      tabIndex={-1}
      aria-label={`Permettre ${name} pour les bases confidentielles`}
      aria-describedby={textId}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onCancel()
      }}
      className="space-y-3 rounded-lg border border-warn bg-page p-4 text-sm"
    >
      <p id={textId} className="font-medium text-warn">
        {`Les passages des documents des bases confidentielles seront envoyés à ${recipient} à chaque question posée avec ${name}. Ils quitteront l'infrastructure de la plateforme.`}
      </p>
      <div className="flex gap-2">
        <button
          type="button"
          disabled={disabled}
          onClick={onConfirm}
          className={CONFIRM_BUTTON}
        >
          Permettre pour les bases confidentielles
        </button>
        <button
          type="button"
          onClick={onCancel}
          className={SMALL_BUTTON}
        >
          Annuler
        </button>
      </div>
    </div>
  )
}

function Providers({ providers }: { providers: ProviderState[] }) {
  const headingId = useId()
  return (
    <div className="space-y-2">
      <h3 id={headingId} className="font-semibold">
        Fournisseurs
      </h3>
      <ul aria-labelledby={headingId} className="space-y-1 text-sm">
        {providers.map((p) => (
          <li key={p.provider}>
            {`${PROVIDER_LABELS[p.provider]} : ${p.configured ? 'configuré' : 'non configuré'}`}
          </li>
        ))}
      </ul>
    </div>
  )
}
