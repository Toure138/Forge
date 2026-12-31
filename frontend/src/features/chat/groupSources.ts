import type { CitedSource, OutsideItem, OutsideUse, ToolSource, WebSource, WebUse } from '../../lib/api'

/** What a Mission cites besides documents, numbered with them (specs 037, 044). */
export interface OtherSources {
  pages: readonly WebSource[]
  items: readonly OutsideItem[]
  tools: readonly ToolSource[]
  /** Opens an email or an event again. */
  missionId: string
}
export const NO_OTHERS: OtherSources = { pages: [], items: [], tools: [], missionId: '' }

export function othersOf(
  web: WebUse | null,
  outside: OutsideUse | null,
  missionId = '',
): OtherSources {
  if (web === null && outside === null) return NO_OTHERS
  return {
    pages: web?.sources ?? [],
    items: outside?.items ?? [],
    tools: outside?.tools ?? [],
    missionId,
  }
}

export function numbersOf({ pages, items, tools }: OtherSources): number[] {
  return [...pages, ...items, ...tools].map(({ n }) => n)
}

/** Where a document comes from, in words; null when it is not known (spec 026, FR-5; spec 017). */
export function placeOf(source: CitedSource): string | null {
  if (source.origin != null) return null // said by its own lines (spec 051)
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

/** The sources of one page of the web (spec 037), as those of a document. */
export function groupPages(sources: readonly WebSource[]): [WebSource, ...WebSource[]][] {
  return groupBy(sources, (source) => source.address)
}

/** What one external tool answered, call after call (spec 044). */
export function groupTools(sources: readonly ToolSource[]): [ToolSource, ...ToolSource[]][] {
  return groupBy(sources, ({ server, tool }) => JSON.stringify([server, tool]))
}

/** What is cited of one email or of one event (spec 044). */
export function groupItems(items: readonly OutsideItem[]): [OutsideItem, ...OutsideItem[]][] {
  return groupBy(items, (item) => item.item_id)
}

function groupBy<Source>(
  sources: readonly Source[],
  keyOf: (source: Source) => string,
): [Source, ...Source[]][] {
  const groups = new Map<string, [Source, ...Source[]]>()
  for (const source of sources) {
    const group = groups.get(keyOf(source))
    if (group === undefined) groups.set(keyOf(source), [source])
    else group.push(source)
  }
  return [...groups.values()]
}
