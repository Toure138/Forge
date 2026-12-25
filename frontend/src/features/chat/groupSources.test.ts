import { expect, it } from 'vitest'
import type { CitedSource } from '../../lib/api'
import { groupSources } from './groupSources'

function source(n: number, documentId: string, documentName: string): CitedSource {
  return {
    n,
    chunk_id: `chunk-${n}`,
    document_id: documentId,
    document_name: documentName,
    knowledge_base_id: 'kb-1',
    knowledge_base_name: 'Contrats',
    address: { location_kind: 'page', page_start: n, page_end: n, heading_path: [] },
    drive_path: null,
  }
}

it('cinq sources, trois documents, deux de même nom', () => {
  const sources = [
    source(1, 'b', 'Bail.pdf'),
    source(2, 'a', 'Annexe.pdf'),
    source(3, 'b', 'Bail.pdf'),
    source(4, 'c', 'Bail.pdf'),
    source(5, 'a', 'Annexe.pdf'),
  ]
  const groups = groupSources(sources)

  expect(groups.map(({ documentId, sources }) => [documentId, sources.map(({ n }) => n)])).toEqual([
    ['b', [1, 3]],
    ['a', [2, 5]],
    ['c', [4]],
  ])
  expect(groups[0].sources[0]).toBe(sources[0])
  expect(groupSources([])).toEqual([])
})
