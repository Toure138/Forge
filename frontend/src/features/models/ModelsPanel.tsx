import { useId } from 'react'
import type { OrganizationModel, ProviderState } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import {
  CAPABILITY_LABELS,
  DESTINATION_SENTENCES,
  PROVIDER_LABELS,
  STATUS_LABELS,
  formatContextWindow,
  formatCost,
} from '../../lib/models'
import { type Draft, type DraftProblem, useOrganizationModels } from './useOrganizationModels'

const cell = 'px-3 py-2 text-left align-top'

const PROBLEMS: Readonly<Record<DraftProblem, string>> = {
  none_allowed: 'Autorisez au moins un modèle.',
  default_not_allowed: 'Choisissez le modèle par défaut parmi les modèles autorisés.',
}

/**
 * Models screen of the active organization (FR-31, `models:manage`): the whole catalog with each
 * model's state, provider, capabilities, context, cost and data destination; allow / remove,
 * choose the default, anomalies (FR-24); the providers' state, never any part of a key (AC-31).
 * « Enregistrer » sends the whole rules in one PUT. The server stays the authority.
 */
export function ModelsPanel({ orgId }: { orgId: string }) {
  const { state, draft, dirty, saving, problem, saveError, saved, toggle, setDefault, save } =
    useOrganizationModels(orgId)
  const radioGroup = useId()

  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">Modèles</h2>
      {state.status === 'loading' && (
        <p className="text-sm text-slate-500">Chargement des modèles…</p>
      )}
      {state.status === 'error' && (
        <p role="alert" className="text-sm text-red-600">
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
              <thead className="border-b border-slate-200 text-slate-500">
                <tr>
                  <th className={cell}>Modèle</th>
                  <th className={cell}>Fournisseur</th>
                  <th className={cell}>État</th>
                  <th className={cell}>Capacités</th>
                  <th className={cell}>Contexte</th>
                  <th className={cell}>Coût indicatif</th>
                  <th className={cell}>Destination des données</th>
                  <th className={cell}>Autorisé</th>
                  <th className={cell}>Par défaut</th>
                </tr>
              </thead>
              <tbody>
                {state.data.models.map((model) => (
                  <ModelRow
                    key={model.id}
                    model={model}
                    draft={draft}
                    radioGroup={radioGroup}
                    disabled={saving}
                    onToggle={() => toggle(model.id)}
                    onDefault={() => setDefault(model.id)}
                  />
                ))}
              </tbody>
            </table>
          </div>
          {problem !== null && (
            <p role="alert" className="text-sm text-red-600">
              {PROBLEMS[problem]}
            </p>
          )}
          {saveError !== null && (
            <p role="alert" className="text-sm text-red-600">
              {messageFor(saveError)}
            </p>
          )}
          {saved && (
            <p role="status" className="text-sm text-green-700">
              Règles enregistrées.
            </p>
          )}
          <button
            type="submit"
            disabled={!dirty || saving}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-white disabled:opacity-50"
          >
            Enregistrer
          </button>
        </form>
      )}
      {state.status === 'ready' && <Providers providers={state.data.providers} />}
    </section>
  )
}

function ModelRow({
  model,
  draft,
  radioGroup,
  disabled,
  onToggle,
  onDefault,
}: {
  model: OrganizationModel
  draft: Draft
  radioGroup: string
  disabled: boolean
  onToggle: () => void
  onDefault: () => void
}) {
  const name = model.display_name
  const available = model.status === 'available'
  const allowed = draft.allowed.has(model.id)
  // Anomaly (FR-24), from the server's rules: allowed but no longer available.
  const anomaly = model.allowed && !available

  return (
    <tr className="border-b border-slate-100">
      <td className={cell}>
        <div className="font-medium">{name}</div>
        <div className="text-slate-500">{model.description}</div>
        {anomaly && (
          <div className="mt-1 inline-block rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800">
            {model.is_default
              ? 'Autorisé mais indisponible, modèle par défaut'
              : 'Autorisé mais indisponible'}
          </div>
        )}
      </td>
      <td className={cell}>{PROVIDER_LABELS[model.provider]}</td>
      <td className={cell}>{STATUS_LABELS[model.status]}</td>
      <td className={cell}>{model.capabilities.map((c) => CAPABILITY_LABELS[c]).join(', ')}</td>
      <td className={`${cell} whitespace-nowrap`}>{formatContextWindow(model.context_window)}</td>
      <td className={cell}>{formatCost(model.cost)}</td>
      <td className={cell}>{DESTINATION_SENTENCES[model.data_destination]}</td>
      <td className={cell}>
        <input
          type="checkbox"
          aria-label={`Autoriser ${name}`}
          checked={allowed}
          // Only an available model may be allowed (FR-11); an allowed one may always be removed.
          disabled={disabled || (!available && !model.allowed)}
          onChange={onToggle}
        />
      </td>
      <td className={cell}>
        {allowed && (
          <input
            type="radio"
            name={radioGroup}
            aria-label={`Modèle par défaut : ${name}`}
            checked={draft.defaultId === model.id}
            // A new default must be available; the current one may stay (FR-24).
            disabled={disabled || (!available && !model.is_default)}
            onChange={onDefault}
          />
        )}
      </td>
    </tr>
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
