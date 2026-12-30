import { describe, expect, it } from 'vitest'
import type { PassageAddress } from './api'
import {
  ACCEPTED_EXTENSIONS,
  ACCEPT_ATTRIBUTE,
  DOCUMENT_STATUS_LABELS,
  ERROR_REASON_LABELS,
  KB_ROLE_LABELS,
  LEVEL_LABELS,
  MEDIA_TYPE_LABELS,
  OUTCOME_LABELS,
  formatAddress,
  isAcceptedFileName,
} from './knowledgeBases'

// Recopied from the contract (backend/app/schemas/{knowledge_bases,documents,agents}.py), in order.
const LEVELS = ['standard', 'confidential']
const ROLES = ['owner', 'editor', 'reader']
const STATUSES = ['pending', 'processing', 'indexed', 'error']
const REASONS = [
  'password_protected',
  'unreadable',
  'no_text',
  'too_long',
  'dangerous_content',
  'timeout',
  'internal_error',
]
const OUTCOMES = ['acted', 'answered', 'not_found', 'no_source', 'no_documents', 'unsourced']
const MEDIA_TYPES = ['pdf', 'docx', 'pptx', 'xlsx', 'png', 'jpeg', 'tiff', 'txt', 'md', 'csv', 'html']

const address = (overrides: Partial<PassageAddress>): PassageAddress => ({
  location_kind: 'none',
  page_start: null,
  page_end: null,
  heading_path: [],
  ...overrides,
})

describe('lib/knowledgeBases', () => {
  it('every level, base role, status, error reason, outcome and format has a French label', () => {
    // The Records are exhaustive (tsc refuses a missing value); the keys mirror the backend lists.
    const cases: [Readonly<Record<string, string>>, string[]][] = [
      [LEVEL_LABELS, LEVELS],
      [KB_ROLE_LABELS, ROLES],
      [DOCUMENT_STATUS_LABELS, STATUSES],
      [ERROR_REASON_LABELS, REASONS],
      [OUTCOME_LABELS, OUTCOMES],
      [MEDIA_TYPE_LABELS, MEDIA_TYPES],
    ]
    for (const [labels, keys] of cases) {
      expect(Object.keys(labels).sort()).toEqual([...keys].sort())
      const values = Object.values(labels)
      for (const value of values) {
        expect(value).toMatch(/[A-Za-zÀ-ÿ]/)
        // Never a technical detail: no identifier, no code.
        expect(value).not.toMatch(/[_{}<>]/)
      }
      expect(new Set(values).size).toBe(values.length)
    }
  })

  it('labels follow the words of the spec (FR-5, FR-28, FR-55)', () => {
    expect(LEVEL_LABELS).toEqual({ standard: 'Standard', confidential: 'Confidentiel' })
    expect(KB_ROLE_LABELS).toEqual({
      owner: 'Propriétaire de base',
      editor: 'Éditeur',
      reader: 'Lecteur',
    })
    expect(DOCUMENT_STATUS_LABELS).toEqual({
      pending: 'En attente',
      processing: 'En cours',
      indexed: 'Indexé',
      error: 'En erreur',
    })
    expect(ERROR_REASON_LABELS).toEqual({
      password_protected: 'Fichier protégé par mot de passe',
      unreadable: 'Fichier illisible ou corrompu',
      no_text: 'Aucun texte exploitable',
      too_long: 'Document trop long',
      dangerous_content: 'Contenu dangereux',
      timeout: 'Délai dépassé',
      internal_error: 'Erreur interne',
    })
  })

  it('accepted extensions are exactly the formats of FR-15', () => {
    // FR-15: PDF, DOCX, PPTX, XLSX, images (PNG, JPEG, TIFF), plain text, Markdown, CSV and HTML,
    // with the extensions of backend/app/services/file_checks.py.
    expect(ACCEPTED_EXTENSIONS).toEqual({
      pdf: ['.pdf'],
      docx: ['.docx'],
      pptx: ['.pptx'],
      xlsx: ['.xlsx'],
      png: ['.png'],
      jpeg: ['.jpg', '.jpeg'],
      tiff: ['.tif', '.tiff'],
      txt: ['.txt'],
      md: ['.md', '.markdown'],
      csv: ['.csv'],
      html: ['.html', '.htm'],
    })
    expect(ACCEPT_ATTRIBUTE).toBe(
      '.pdf,.docx,.pptx,.xlsx,.png,.jpg,.jpeg,.tif,.tiff,.txt,.md,.markdown,.csv,.html,.htm',
    )
  })

  it('a file name is accepted by its extension, whatever its case', () => {
    for (const name of ['Contrat.pdf', 'scan.JPG', 'Notes.Markdown', 'page.htm', 'a.b.tiff']) {
      expect(isAcceptedFileName(name), name).toBe(true)
    }
    // ZIP archives, old binary Office formats, SVG and the rest: refused (FR-15, Q1, R1).
    for (const name of [
      'archive.zip',
      'ancien.doc',
      'ancien.xls',
      'ancien.ppt',
      'logo.svg',
      'script.exe',
      'pdf',
      // A leading dot is not an extension (same rule as the server's `media_type_for`).
      '.pdf',
      '.pdf.exe',
      'sans extension',
      'Contrat.pdf ',
    ]) {
      expect(isAcceptedFileName(name), name).toBe(false)
    }
  })

  it('formatAddress: headings path, then page, slide or sheet (FR-44, R3)', () => {
    expect(
      formatAddress(
        address({
          location_kind: 'page',
          page_start: 4,
          page_end: 4,
          heading_path: ['Article 9 Résiliation'],
        }),
      ),
    ).toBe('Article 9 Résiliation › page 4')
    expect(formatAddress(address({ location_kind: 'slide', page_start: 3, page_end: 3 }))).toBe(
      'diapositive 3',
    )
    expect(formatAddress(address({ location_kind: 'sheet', page_start: 2, page_end: 2 }))).toBe(
      'feuille 2',
    )
    // DOCX, text formats, HTML: no pages, the headings path alone (R3).
    expect(formatAddress(address({ heading_path: ['Contrat', 'Article 9 Résiliation'] }))).toBe(
      'Contrat › Article 9 Résiliation',
    )
  })

  it('formatAddress: ranges, an empty address, and untrusted titles kept as plain text', () => {
    expect(formatAddress(address({ location_kind: 'page', page_start: 4, page_end: 5 }))).toBe(
      'pages 4 à 5',
    )
    expect(formatAddress(address({ location_kind: 'slide', page_start: 3, page_end: 4 }))).toBe(
      'diapositives 3 à 4',
    )
    expect(formatAddress(address({ location_kind: 'sheet', page_start: 1, page_end: 2 }))).toBe(
      'feuilles 1 à 2',
    )
    expect(formatAddress(address({}))).toBe('')
    // Blank titles are skipped; a kind without its number shows the headings only.
    expect(
      formatAddress(address({ location_kind: 'page', heading_path: ['  ', 'Annexe', ''] })),
    ).toBe('Annexe')
    // Titles come from the documents: returned as they are, to be rendered as React text.
    expect(formatAddress(address({ heading_path: ['<img src=x onerror=alert(1)>'] }))).toBe(
      '<img src=x onerror=alert(1)>',
    )
  })
})
