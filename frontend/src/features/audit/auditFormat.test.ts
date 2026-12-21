import { describe, expect, it } from 'vitest'
import type { AuditAction, AuditDetailValue } from '../../lib/api'
import { type AuditEntry, detailLines } from './auditFormat'

const entry = (action: AuditAction, details: Record<string, AuditDetailValue>): AuditEntry => ({
  action,
  target_type: action === 'agent.run' ? 'agent' : null,
  target_id: action === 'agent.run' ? 'rag' : null,
  details,
  subject: null,
})

describe('detailLines', () => {
  // Spec 007, AC-22 (QP3): the keys written by `search.origin_counts` (backend, T015).
  it.each(['knowledge_base.search', 'agent.run'] as const)('compteurs par canal [%s]', (action) => {
    const lines = detailLines(
      entry(action, {
        knowledge_base_ids: 'kb-1',
        passages: 6,
        passages_sense_only: 3,
        passages_words_only: 1,
        passages_both: 2,
        document_ids: 'doc-1',
        drive_passages: 4,
        drive_prefiltered: 1,
        drive_excluded_live: 2,
        drive_checks: 3,
        drive_checks_ms: 120,
        drive_connection: 'connected',
      }),
    )

    expect(lines).toContain('Passages trouvés par le sens seul : 3')
    expect(lines).toContain('Passages trouvés par les mots exacts seuls : 1')
    expect(lines).toContain('Passages trouvés par les deux : 2')
    // The counters follow the number of passages, never a raw key.
    expect(lines.indexOf('Passages trouvés par le sens seul : 3')).toBe(
      lines.indexOf('Passages : 6') + 1,
    )
    expect(lines.join('\n')).not.toMatch(/passages_|drive/i)
  })
})
