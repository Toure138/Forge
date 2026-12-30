/** Test data of the runs of a workflow (spec 018): Carole's « Comparer des contrats ». */
import type { WorkflowApproval, WorkflowFinal, WorkflowRun } from '../lib/api'
import { CITATION, NORD, SUD, ev } from './analysis'
import { LAUNCH_PREVIEW } from './fixtures'

export const RUN = '5d7c1f0a-6b2e-4c3d-8a9b-0c1d2e3f4a5b'
export const READ_RUN = `GET /api/workflow-runs/${RUN}`
export const APPROVE_RUN = `POST /api/workflow-runs/${RUN}/approve`
export const REFUSE_RUN = `POST /api/workflow-runs/${RUN}/refuse`
export const STOP_RUN = `POST /api/workflow-runs/${RUN}/stop`

const { steps, model, workflow_id } = LAUNCH_PREVIEW

/** The list of « Vérifier la liste »; nothing was spent yet. */
export const LIST_APPROVAL: WorkflowApproval = {
  kind: 'documents',
  emails: [],
  events: [],
  message: 'Retirez les contrats inutiles.',
  // Local time, in a time zone or another: « 25/12/2026 09:12 » or « demain 9 h 12 ».
  deadline: new Date(2026, 11, 25, 9, 12).toISOString(),
  documents: [
    { document_id: NORD.document_id, name: NORD.name, pages: 12 },
    { document_id: SUD.document_id, name: SUD.name, pages: 1 },
  ],
  text: null,
  citations: [],
  spent_usd: 0,
  reserved_usd: 2.07,
  may_stop_early: false,
  blocks: [],
}
/** A text written by a first « Rédiger ». */
export const TEXT_APPROVAL: WorkflowApproval = {
  ...LIST_APPROVAL,
  kind: 'text',
  message: '',
  documents: [],
  text: '# Faits\n\nLe préavis est de **trois mois** [1], selon le bon [7].',
  citations: [CITATION],
  spent_usd: 1,
  reserved_usd: 3,
}

export const waitingRun = (approval: WorkflowApproval = LIST_APPROVAL): WorkflowRun => ({
  run_id: RUN,
  workflow_id,
  status: 'waiting',
  ended_reason: null,
  steps,
  step_index: 2,
  model,
  approval,
})
/** A run that no longer waits, as the server tells it. */
export const endedRun = (
  status: WorkflowRun['status'],
  ended_reason: WorkflowRun['ended_reason'] = null,
): WorkflowRun => ({ ...waitingRun(), status, ended_reason, approval: null })

export const RUN_STARTED = ev('metadata', { run_id: RUN, steps, model })
export const searching = ev('step', { step_index: 1, block: 'search' })
export const reading = (documents_read: number, documents_total: number) =>
  ev('step', { step_index: 3, block: 'read', documents_read, documents_total })
export const writing = ev('step', { step_index: 4, block: 'write' })
export const approvalEvent = (approval: WorkflowApproval = LIST_APPROVAL) =>
  ev('approval', waitingRun(approval)) + ev('done')
export const runError = (code: string, step_index: number | null) =>
  ev('error', { code, message: 'Raw server message.', step_index }) + ev('done')

/** « Tableau des différences »: two contracts, read whole. */
export const RUN_RESULT: WorkflowFinal = {
  text: '# Préavis\n\n| Contrat | Préavis |\n|---|---|\n| Nord | **Trois mois** [1] |\n| Sud | Selon le bon [7] |',
  outcome: 'answered',
  source: 'bases',
  email_sources: [],
  event_sources: [],
  citations: [CITATION],
  readings: [
    { document_id: NORD.document_id, name: NORD.name, reading: 'full' },
    { document_id: SUD.document_id, name: SUD.name, reading: 'full' },
  ],
  limits: [],
  incomplete: false,
  truncated: false,
  failed_step: null,
  cost_usd: 1.234567,
  blocks: [],
  seal: 'c2NlYXUtZGUtdGVzdA',
}
export const finalEvent = (final: WorkflowFinal = RUN_RESULT) => ev('final', final) + ev('done')
