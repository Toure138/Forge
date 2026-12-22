import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Document, setCsrfToken } from '../../lib/api'
import { messageFor } from '../../lib/errors'
import {
  type FetchCall,
  type Handler,
  apiError,
  callsTo,
  jsonResponse,
  mockFetch,
} from '../../test/fetch'
import { UploadZone } from './UploadZone'

const UPLOAD = 'POST /api/knowledge-bases/kb-contrats/documents'

/** A file as a folder picker gives it: its path in the folder in `webkitRelativePath`. */
function file(name: string, folderPath?: string): File {
  const f = new File([`content of ${name}`], name, { type: 'application/octet-stream' })
  if (folderPath !== undefined) {
    Object.defineProperty(f, 'webkitRelativePath', { value: `${folderPath}/${name}` })
  }
  return f
}

const sentName = (call: FetchCall) => decodeURIComponent(call.headers.get('X-File-Name') ?? '')

/** The server: 201 `pending` for any file, except the names refused with `code`. */
function created(refused: Record<string, [number, string]> = {}): Handler {
  return (call) => {
    const name = sentName(call)
    const refusal = refused[name]
    if (refusal !== undefined) return apiError(refusal[0], refusal[1])(call)
    const document: Document = {
      id: `doc-${name}`,
      name,
      media_type: 'pdf',
      size_bytes: 10,
      status: 'pending',
      error_reason: null,
      page_count: null,
      created_at: '2026-12-09T10:00:00Z',
      indexed_at: null,
      source: 'upload',
    }
    return jsonResponse(document, 201)
  }
}

// --- Fake File and Directory Entries API (`DataTransferItem.webkitGetAsEntry`) --------------

interface FakeFileEntry {
  isFile: true
  isDirectory: false
  name: string
  fullPath: string
  file: (success: (f: File) => void) => void
}
interface FakeDirectoryEntry {
  isFile: false
  isDirectory: true
  name: string
  fullPath: string
  createReader: () => { readEntries: (success: (entries: FakeEntry[]) => void) => void }
}
type FakeEntry = FakeFileEntry | FakeDirectoryEntry

const fileEntry = (parent: string, name: string): FakeFileEntry => ({
  isFile: true,
  isDirectory: false,
  name,
  fullPath: `${parent}/${name}`,
  file: (success) => success(file(name)),
})

/** A directory whose reader answers in batches of `batch`, like Chrome (100), then `[]`. */
function directoryEntry(
  parent: string,
  name: string,
  children: (path: string) => FakeEntry[],
  batch = 2,
): FakeDirectoryEntry {
  const fullPath = `${parent}/${name}`
  return {
    isFile: false,
    isDirectory: true,
    name,
    fullPath,
    createReader: () => {
      const rest = children(fullPath)
      return {
        readEntries: (success) => setTimeout(() => success(rest.splice(0, batch))),
      }
    },
  }
}

function drop(zone: HTMLElement, entries: FakeEntry[]) {
  const items = entries.map((entry) => ({ kind: 'file', webkitGetAsEntry: () => entry }))
  fireEvent.dragOver(zone, { dataTransfer: { items, files: [], types: ['Files'] } })
  fireEvent.drop(zone, { dataTransfer: { items, files: [], types: ['Files'] } })
}

const zone = () => screen.getByRole('region', { name: 'Zone de dépôt' })
const results = () => screen.getByRole('list', { name: 'Résultat du dépôt' })
const resultTexts = () =>
  within(results())
    .getAllByRole('listitem')
    .map((li) => li.textContent)

/** Dispatches `beforeunload` as the browser does: true when the page asks for a warning. */
function leaveIsWarned(): boolean {
  const event = new Event('beforeunload', { cancelable: true })
  window.dispatchEvent(event)
  return event.defaultPrevented
}

/** A transfer that never ends, aborted like a real `fetch` when its signal is. */
function neverAnswered(call: FetchCall): Promise<Response> {
  return new Promise<Response>((_resolve, reject) => {
    call.signal?.addEventListener('abort', () =>
      reject(new DOMException('The operation was aborted.', 'AbortError')),
    )
  })
}

function renderZone(onUploaded = vi.fn()) {
  render(<UploadZone orgId="org-acme" kbId="kb-contrats" onUploaded={onUploaded} />)
  return onUploaded
}

beforeEach(() => setCsrfToken('csrf-carole'))
afterEach(() => {
  setCsrfToken(null)
  vi.restoreAllMocks()
})

describe('UploadZone', () => {
  it('dossier : un résultat par fichier, le piégé refusé avec sa raison', async () => {
    // AC-21: 20 files, one of them an executable renamed into a PDF.
    const names = Array.from({ length: 19 }, (_, i) => `contrat-${i + 1}.pdf`)
    const folder = [...names.slice(0, 7), 'facture.pdf', ...names.slice(7)].map((n) =>
      file(n, 'Contrats/2026'),
    )
    const spy = mockFetch({ [UPLOAD]: created({ 'facture.pdf': [422, 'file_type_mismatch'] }) })
    const onUploaded = renderZone()

    await userEvent.upload(screen.getByLabelText('Choisir un dossier'), folder)

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '19 fichiers déposés, 1 refusé.',
    )
    expect(within(results()).getAllByRole('listitem')).toHaveLength(20)
    expect(resultTexts()).toContain(
      `Contrats/2026/facture.pdf : refusé. ${messageFor('file_type_mismatch')}`,
    )
    expect(resultTexts()).toContain('Contrats/2026/contrat-1.pdf : déposé, en attente de lecture.')
    expect(resultTexts().filter((t) => t?.endsWith('déposé, en attente de lecture.'))).toHaveLength(
      19,
    )
    expect(screen.queryByText('Raw server message.')).not.toBeInTheDocument()

    // One request per file; the folder tree is not kept: the name alone is sent (FR-14).
    const uploads = callsTo(spy, UPLOAD)
    expect(uploads.map(sentName).sort()).toEqual([...names, 'facture.pdf'].sort())
    for (const call of uploads) {
      expect(call.headers.get('X-Upload-Batch-Size')).toBe('20')
      expect(call.headers.get('Content-Type')).toBe('application/octet-stream')
      expect(call.headers.get('X-CSRF-Token')).toBe('csrf-carole')
      expect(call.headers.get('X-Organization-Id')).toBe('org-acme')
    }
    expect(onUploaded).toHaveBeenCalledTimes(1)
  })

  it("glisser-déposer d'un dossier (parcours récursif de webkitGetAsEntry) puis sélecteur de fichiers", async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    const onUploaded = renderZone()
    const contrats = directoryEntry('', 'Contrats', (path) => [
      fileEntry(path, 'cadre.pdf'),
      directoryEntry(path, 'Annexes', (sub) => [
        fileEntry(sub, 'annexe-1.pdf'),
        fileEntry(sub, 'annexe-2.docx'),
        fileEntry(sub, 'annexe-3.xlsx'),
      ]),
      fileEntry(path, 'avenant.pdf'),
    ])

    drop(zone(), [contrats, fileEntry('', 'note.txt')])

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '6 fichiers déposés.',
    )
    expect(resultTexts()).toEqual([
      'Contrats/cadre.pdf : déposé, en attente de lecture.',
      'Contrats/Annexes/annexe-1.pdf : déposé, en attente de lecture.',
      'Contrats/Annexes/annexe-2.docx : déposé, en attente de lecture.',
      'Contrats/Annexes/annexe-3.xlsx : déposé, en attente de lecture.',
      'Contrats/avenant.pdf : déposé, en attente de lecture.',
      'note.txt : déposé, en attente de lecture.',
    ])
    expect(callsTo(spy, UPLOAD).map((c) => c.headers.get('X-Upload-Batch-Size'))).toEqual(
      Array(6).fill('6'),
    )

    // Then two files through the file picker (AC-83): a new upload, its own results.
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [
      file('devis.pdf'),
      file('lettre.md'),
    ])

    await vi.waitFor(() =>
      expect(resultTexts()).toEqual([
        'devis.pdf : déposé, en attente de lecture.',
        'lettre.md : déposé, en attente de lecture.',
      ]),
    )
    const second = callsTo(spy, UPLOAD).slice(6)
    expect(second.map(sentName)).toEqual(['devis.pdf', 'lettre.md'])
    expect(second.map((c) => c.headers.get('X-Upload-Batch-Size'))).toEqual(['2', '2'])
    expect(onUploaded).toHaveBeenCalledTimes(2)
  })

  it('sélecteur de dossier webkitdirectory', async () => {
    mockFetch({ [UPLOAD]: created() })
    renderZone()

    const folderPicker = screen.getByLabelText('Choisir un dossier')
    expect(folderPicker).toHaveAttribute('type', 'file')
    expect(folderPicker).toHaveAttribute('webkitdirectory')
    expect(folderPicker).toHaveAttribute('multiple')
    const filePicker = screen.getByLabelText('Choisir des fichiers')
    expect(filePicker).not.toHaveAttribute('webkitdirectory')
    expect(filePicker).toHaveAttribute('multiple')
    // The file picker proposes the accepted formats only (FR-15).
    expect(filePicker.getAttribute('accept')?.split(',')).toEqual(
      expect.arrayContaining(['.pdf', '.docx', '.md', '.markdown', '.htm', '.tif']),
    )
    expect(filePicker.getAttribute('accept')).not.toContain('.zip')
  })

  it('format non accepté : refusé sans envoi, les autres déposés', async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    renderZone()

    drop(zone(), [fileEntry('', 'archive.zip'), fileEntry('', 'contrat.PDF')])

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '1 fichier déposé, 1 refusé.',
    )
    expect(resultTexts()).toEqual([
      `archive.zip : refusé. ${messageFor('unsupported_format')}`,
      'contrat.PDF : déposé, en attente de lecture.',
    ])
    expect(callsTo(spy, UPLOAD).map(sentName)).toEqual(['contrat.PDF'])
    // The size of the whole upload, as the user made it.
    expect(callsTo(spy, UPLOAD)[0].headers.get('X-Upload-Batch-Size')).toBe('2')
  })

  it('contenu en double : le document existant est nommé', async () => {
    mockFetch({
      [UPLOAD]: () =>
        jsonResponse(
          {
            code: 'duplicate_content',
            message: 'Raw server message.',
            existing_document: { id: 'doc-1', name: '<b>Contrat signé</b>.pdf' },
          },
          409,
        ),
    })
    const { container } = render(
      <UploadZone orgId="org-acme" kbId="kb-contrats" onUploaded={vi.fn()} />,
    )

    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [file('copie.pdf')])

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '1 fichier refusé.',
    )
    expect(resultTexts()).toEqual([
      'copie.pdf : refusé. Ce contenu existe déjà dans cette base sous le nom « <b>Contrat signé</b>.pdf ».',
    ])
    expect(container.querySelector('b')).toBeNull()
  })

  it('plus de 500 fichiers : lot refusé avant tout envoi', async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    const onUploaded = renderZone()

    const many = Array.from({ length: 501 }, (_, i) => file(`doc-${i}.txt`, 'Export'))
    await userEvent.upload(screen.getByLabelText('Choisir un dossier'), many)

    expect(await screen.findByRole('alert')).toHaveTextContent(
      `${messageFor('too_many_files')} Ce dépôt en contient 501, pour 500 au plus.`,
    )
    expect(screen.queryByRole('list', { name: 'Résultat du dépôt' })).not.toBeInTheDocument()
    expect(callsTo(spy, UPLOAD)).toHaveLength(0)
    expect(onUploaded).not.toHaveBeenCalled()

    // Dropped: the walk stops past the limit; nothing is sent either.
    const big = directoryEntry(
      '',
      'Export',
      (path) => Array.from({ length: 700 }, (_, i) => fileEntry(path, `doc-${i}.txt`)),
      100,
    )
    drop(zone(), [big])
    await vi.waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent(
        `${messageFor('too_many_files')} Ce dépôt en contient plus de 500, pour 500 au plus.`,
      ),
    )
    expect(callsTo(spy, UPLOAD)).toHaveLength(0)
  })

  it('500 fichiers : lot accepté', async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    renderZone()

    const limit = Array.from({ length: 500 }, (_, i) => file(`doc-${i}.txt`, 'Export'))
    await userEvent.upload(screen.getByLabelText('Choisir un dossier'), limit)

    expect(
      await screen.findByRole('status', { name: 'Bilan du dépôt' }, { timeout: 5_000 }),
    ).toHaveTextContent('500 fichiers déposés.')
    expect(callsTo(spy, UPLOAD)).toHaveLength(500)
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('envoi deux par deux', async () => {
    let inFlight = 0
    let maxInFlight = 0
    const pending: (() => void)[] = []
    const spy = mockFetch({
      [UPLOAD]: (call) => {
        inFlight += 1
        maxInFlight = Math.max(maxInFlight, inFlight)
        return new Promise<Response>((resolve) => {
          pending.push(() => {
            inFlight -= 1
            // The first file is refused: the next one must leave at once all the same.
            resolve(created({ 'a.pdf': [409, 'duplicate_name'] })(call) as Response)
          })
        })
      },
    })
    renderZone()

    const files = ['a.pdf', 'b.pdf', 'c.pdf', 'd.pdf', 'e.pdf'].map((n) => file(n))
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), files)

    await vi.waitFor(() => expect(callsTo(spy, UPLOAD)).toHaveLength(2))
    expect(callsTo(spy, UPLOAD).map(sentName)).toEqual(['a.pdf', 'b.pdf'])
    expect(resultTexts()).toEqual([
      'a.pdf : envoi en cours…',
      'b.pdf : envoi en cours…',
      "c.pdf : en attente d'envoi.",
      "d.pdf : en attente d'envoi.",
      "e.pdf : en attente d'envoi.",
    ])

    pending.shift()?.()
    await vi.waitFor(() => expect(callsTo(spy, UPLOAD)).toHaveLength(3))
    expect(callsTo(spy, UPLOAD)[2].headers.get('X-File-Name')).toBe('c.pdf')
    expect(resultTexts()[0]).toBe(`a.pdf : refusé. ${messageFor('duplicate_name')}`)
    expect(inFlight).toBe(2)

    while (callsTo(spy, UPLOAD).length < 5 || pending.length > 0) {
      await vi.waitFor(() => expect(pending.length).toBeGreaterThan(0))
      pending.shift()?.()
    }
    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '4 fichiers déposés, 1 refusé.',
    )
    expect(maxInFlight).toBe(2)
    expect(callsTo(spy, UPLOAD).map(sentName)).toEqual(files.map((f) => f.name))
  })

  it('utilisable au clavier', async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    renderZone()

    // Both pickers are native controls with a label, in the Tab order.
    await userEvent.tab()
    expect(screen.getByLabelText('Choisir des fichiers')).toHaveFocus()
    await userEvent.tab()
    expect(screen.getByLabelText('Choisir un dossier')).toHaveFocus()
    await userEvent.tab({ shift: true })
    const picker = screen.getByLabelText('Choisir des fichiers')
    expect(picker).toHaveFocus()

    await userEvent.upload(picker, [file('rapport.pdf')])

    // Results are announced without moving the focus.
    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '1 fichier déposé.',
    )
    expect(results()).toHaveAttribute('aria-live', 'polite')
    expect(callsTo(spy, UPLOAD).map(sentName)).toEqual(['rapport.pdf'])
  })

  it('avertissement beforeunload pendant un transfert, retiré à la fin', async () => {
    // T083: closing or reloading the tab while a file is being sent asks the browser to warn.
    const pending: (() => void)[] = []
    mockFetch({
      [UPLOAD]: (call) =>
        new Promise<Response>((resolve) => {
          pending.push(() => resolve(created()(call) as Response))
        }),
    })
    renderZone()
    expect(leaveIsWarned()).toBe(false)

    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [
      file('a.pdf'),
      file('b.pdf'),
    ])
    await vi.waitFor(() => expect(pending).toHaveLength(2))

    expect(leaveIsWarned()).toBe(true)
    pending.shift()?.()
    await vi.waitFor(() => expect(resultTexts()[0]).toBe('a.pdf : déposé, en attente de lecture.'))
    // One file is still on its way: the warning stays.
    expect(leaveIsWarned()).toBe(true)
    pending.shift()?.()

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '2 fichiers déposés.',
    )
    // The listener is removed by an effect that runs after the summary is rendered.
    await vi.waitFor(() => expect(leaveIsWarned()).toBe(false))
  })

  it('aucun avertissement sans transfert en cours', async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    const { unmount } = render(
      <UploadZone orgId="org-acme" kbId="kb-contrats" onUploaded={vi.fn()} />,
    )
    expect(leaveIsWarned()).toBe(false)

    // A refused upload (nothing sent) and a finished one leave nothing behind.
    drop(zone(), [fileEntry('', 'archive.zip')])
    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '1 fichier refusé.',
    )
    expect(leaveIsWarned()).toBe(false)
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [file('rapport.pdf')])
    await vi.waitFor(() =>
      expect(screen.getByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
        '1 fichier déposé.',
      ),
    )
    expect(callsTo(spy, UPLOAD)).toHaveLength(1)
    expect(leaveIsWarned()).toBe(false)

    unmount()
    expect(leaveIsWarned()).toBe(false)
  })

  it('transfert annulé en quittant : avertissement retiré', async () => {
    mockFetch({ [UPLOAD]: (call) => neverAnswered(call) })
    const { unmount } = render(
      <UploadZone orgId="org-acme" kbId="kb-contrats" onUploaded={vi.fn()} />,
    )
    await userEvent.upload(screen.getByLabelText('Choisir des fichiers'), [file('a.pdf')])
    await vi.waitFor(() => expect(leaveIsWarned()).toBe(true))

    unmount()

    expect(leaveIsWarned()).toBe(false)
  })

  it("nom encodé dans l'en-tête, rien d'autre de l'arborescence", async () => {
    const spy = mockFetch({ [UPLOAD]: created() })
    renderZone()

    await userEvent.upload(screen.getByLabelText('Choisir un dossier'), [
      file('Résiliation <1>.pdf', 'Dossiers/Client'),
    ])

    expect(await screen.findByRole('status', { name: 'Bilan du dépôt' })).toHaveTextContent(
      '1 fichier déposé.',
    )
    expect(callsTo(spy, UPLOAD)[0].headers.get('X-File-Name')).toBe(
      encodeURIComponent('Résiliation <1>.pdf'),
    )
  })
})
