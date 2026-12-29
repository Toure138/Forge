import type { CitedSource } from '../../lib/api'

/** Where a document comes from, in words; null when it is not known (spec 026, FR-5; spec 017). */
export function placeOf(source: CitedSource): string | null {
  if (source.attachment === true) return 'Fichier joint'
  const { knowledge_base_name: base } = source
  return base === null ? null : `Base : ${base}`
}

/** The sources of one document, in their order; what is said of the document is in each of them. */
export interface SourceDocument {
  documentId: string
  sources: [CitedSource, ...CitedSource[]]
}

/**
 * The sources of an answer by document (spec 026, FR-4), each at the place of its first source.
 * Two documents with the same name stay two.
 */
export function groupSources(sources: readonly CitedSource[]): SourceDocument[] {
  const documents = new Map<string, SourceDocument>()
  for (const source of sources) {
    const document = documents.get(source.document_id)
    if (document === undefined) {
      documents.set(source.document_id, { documentId: source.document_id, sources: [source] })
    } else {
      document.sources.push(source)
    }
  }
  return [...documents.values()]
}
