import type { ReactNode } from 'react'
import type { SupportSheet, SupportSheetError } from '../../lib/api'
import { SUSPENSION_LABELS } from '../../lib/drive'
import { formatDate, formatDateTime, formatMonth } from '../../lib/format'
import { DOCUMENT_STATUS_LABELS, ERROR_REASON_LABELS } from '../../lib/knowledgeBases'
import { MAIL_SENDING_LABELS } from '../../lib/emails'
import { ROLES, ROLE_LABELS } from '../../lib/roles'
import { failureLabel } from '../audit/auditFormat'

const DOLLARS = new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'USD' })
const dollars = (micros: number) => DOLLARS.format(micros / 1_000_000)
const limit = (micros: number | null) => (micros === null ? 'aucune' : dollars(micros))
const yes = (value: boolean) => (value ? 'oui' : 'non')

const ACCESS = {
  off: 'non',
  standard: 'standard',
  confidential: 'standard et confidentiel',
} as const

const AGENTS: Readonly<Record<SupportSheetError['agent'], string>> = {
  assistant: 'Assistant',
  rag: 'Documents',
  analyst: 'Analyste',
  mission: 'Mission',
  configured: 'Assistant configuré',
  workflow: 'Workflow',
  workflow_proposal: 'Proposition de workflow',
}

/** The French word of a closed value; the value itself when this page does not know it yet. */
function word(labels: Readonly<Record<string, string>>, value: string): string {
  return Object.hasOwn(labels, value) ? labels[value] : value
}

/** One part of the sheet (spec 031, FR-9): numbers, dates and closed values. */
export function SupportSheetView({ sheet }: { sheet: SupportSheet }) {
  switch (sheet.part) {
    case 'organization':
      return (
        <Facts
          facts={[
            ['Nom', sheet.name],
            ['Créée le', formatDate(sheet.created_at)],
            ...ROLES.map((role): [string, ReactNode] => [
              ROLE_LABELS[role],
              sheet.members[role] ?? 0,
            ]),
          ]}
        />
      )
    case 'settings':
      return (
        <Facts
          facts={[
            ['Modèles permis', sheet.allowed_model_ids.join(', ')],
            ['Modèle par défaut', sheet.default_model_id],
            ['Modèles du confidentiel', sheet.confidential_model_ids.join(', ') || 'aucun'],
            ["Limite de l'organisation", limit(sheet.organization_limit_micros)],
            ["Limite d'un membre", limit(sheet.member_limit_micros)],
            ["Limite d'un invité", limit(sheet.guest_limit_micros)],
            ['Envoi vers Google', yes(sheet.result_export_enabled)],
            ['Fichiers faits d’un résultat', yes(sheet.result_files_enabled)],
            ['Courriels', ACCESS[sheet.mail_access]],
            ['Agenda', ACCESS[sheet.calendar_access]],
            ['Envoi de courriels', MAIL_SENDING_LABELS[sheet.mail_sending]],
            ['Copilote', ACCESS[sheet.copilot_access]],
            ['Copilote : agir sur les pages', yes(sheet.copilot_acts)],
            ['Web', yes(sheet.web_enabled)],
          ]}
        />
      )
    case 'documents':
      return (
        <Numbered name="Base" empty="Aucune base" entries={sheet.bases}>
          {({ statuses, reasons }) => (
            <>
              <Counts counts={statuses} labels={DOCUMENT_STATUS_LABELS} empty="Aucun document" />
              <Counts counts={reasons} labels={ERROR_REASON_LABELS} />
            </>
          )}
        </Numbered>
      )
    case 'drive':
      return (
        <Numbered name="Dossier" empty="Aucun dossier Drive" entries={sheet.folders}>
          {({ state, reason, last_success_at }) => (
            <>
              <p>{state === 'active' ? 'Actif' : 'Suspendu'}</p>
              {reason !== null && <p className="first-letter:uppercase">{word(SUSPENSION_LABELS, reason)}</p>}
              <p className="text-muted">
                {last_success_at === null
                  ? 'Jamais synchronisé'
                  : `Synchronisé le ${formatDateTime(last_success_at)}`}
              </p>
            </>
          )}
        </Numbered>
      )
    case 'errors':
      return sheet.errors.length === 0 ? (
        <p className="text-muted">Aucune erreur depuis 30 jours</p>
      ) : (
        <ul className="divide-y divide-line">
          {sheet.errors.map((error, index) => (
            <li key={index} className="py-2">
              <p className="font-medium first-letter:uppercase">
                {error.reason === null ? 'Raison inconnue' : failureLabel(error.reason)}
              </p>
              <p className="text-muted wrap-anywhere">
                {formatDateTime(error.occurred_at)}, {AGENTS[error.agent]}
                {error.model_id !== null && `, ${error.model_id}`}
              </p>
            </li>
          ))}
        </ul>
      )
    case 'spending':
      return <Facts facts={[[formatMonth(sheet.month), dollars(sheet.used_micros)]]} />
  }
}

function Facts({ facts }: { facts: [string, ReactNode][] }) {
  return (
    <dl className="grid gap-x-4 gap-y-1 split:grid-cols-[max-content_1fr]">
      {facts.map(([label, value]) => (
        <div key={label} className="contents">
          <dt className="text-muted">{label}</dt>
          <dd className="wrap-anywhere max-split:pb-2">{value}</dd>
        </div>
      ))}
    </dl>
  )
}

function Numbered<T extends { number: number }>({
  name,
  empty,
  entries,
  children,
}: {
  name: string
  empty: string
  entries: T[]
  children: (entry: T) => ReactNode
}) {
  if (entries.length === 0) return <p className="text-muted">{empty}</p>
  return (
    <ul className="divide-y divide-line">
      {entries.map((entry) => (
        <li key={entry.number} className="space-y-1 py-3">
          <p className="font-medium">
            {name} {entry.number}
          </p>
          {children(entry)}
        </li>
      ))}
    </ul>
  )
}

function Counts({
  counts,
  labels,
  empty,
}: {
  counts: Readonly<Record<string, number>>
  labels: Readonly<Record<string, string>>
  empty?: string
}) {
  const entries = Object.entries(counts)
  if (entries.length === 0) return empty === undefined ? null : <p>{empty}</p>
  return (
    <ul>
      {entries.map(([value, count]) => (
        <li key={value}>
          {word(labels, value)} : {count}
        </li>
      ))}
    </ul>
  )
}
