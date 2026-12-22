import { describe, expect, it } from 'vitest'
import { DRIVE_FILE_ID, HOSTILE_NAME } from '../test/fixtures'
import {
  CONNECTION_STATE_LABELS,
  FILE_STATUS_LABELS,
  LIMIT_LABELS,
  MOUNT_STATUS_LABELS,
  SKIP_REASON_LABELS,
  SUSPENSION_LABELS,
  driveOpenUrl,
  formatDrivePath,
  isDriveId,
  parseFolderInput,
} from './drive'

const FOLDER_ID = '1FolderContratsPartages'

describe('drive labels', () => {
  it('a label for each value of the closed lists, all distinct in a list', () => {
    // Recopied from backend/app/schemas/drive.py: a new value fails here.
    const lists: [Readonly<Record<string, string>>, string[]][] = [
      [CONNECTION_STATE_LABELS, ['connected', 'reconnect_required', 'not_connected']],
      [MOUNT_STATUS_LABELS, ['syncing', 'up_to_date', 'delayed', 'suspended']],
      [
        SUSPENSION_LABELS,
        [
          'holder_connection_unusable',
          'holder_not_editor',
          'holder_left_organization',
          'holder_lost_folder_access',
        ],
      ],
      [LIMIT_LABELS, ['files', 'depth']],
      [
        SKIP_REASON_LABELS,
        ['unsupported_format', 'file_type_mismatch', 'file_too_large', 'export_failed'],
      ],
      [FILE_STATUS_LABELS, ['pending', 'processing', 'indexed', 'error', 'ignored']],
    ]
    for (const [labels, values] of lists) {
      expect(Object.keys(labels).sort()).toEqual([...values].sort())
      expect(new Set(Object.values(labels)).size).toBe(values.length)
      for (const label of Object.values(labels)) expect(label).toMatch(/^[^_{}<>]+$/)
    }
  })

  it('formatDrivePath joins the folder names, as they are', () => {
    expect(formatDrivePath(['Contrats partagés', 'Archives'])).toBe('Contrats partagés › Archives')
    expect(formatDrivePath([HOSTILE_NAME])).toBe(HOSTILE_NAME)
    expect(formatDrivePath([])).toBe('')
  })
})

describe('lien « ouvrir dans Drive » (P13, AC-48)', () => {
  it("l'adresse fixe de Drive, suivie du seul identifiant validé", () => {
    const url = driveOpenUrl(DRIVE_FILE_ID)
    expect(url?.href).toBe(`https://drive.google.com/open?id=${DRIVE_FILE_ID}`)
    expect(url?.origin).toBe('https://drive.google.com')
    expect([...(url?.searchParams.entries() ?? [])]).toEqual([['id', DRIVE_FILE_ID]])
  })

  it.each([
    ['adresse complète', 'https://attaquant.example/1AbCdEfGhIjKl'],
    ['adresse sans protocole', '//attaquant.example/1AbCdEfGhIjKl'],
    ['script', 'javascript:alert(1234567890)'],
    ['/', '1AbCdEfGh/IjKlMnOp'],
    ['?', '1AbCdEfGh?IjKlMnOp'],
    [':', '1AbCdEfGh:IjKlMnOp'],
    ['&', '1AbCdEfGh&usp=sharing'],
    ['#', '1AbCdEfGhIjKl#x'],
    ['%', '1AbCdEfGh%2FIjKl'],
    ['@', 'drive@attaquant.example'],
    ['espace', '1AbCdEfGh IjKlMnOp'],
    ['fin de ligne', `${DRIVE_FILE_ID}\n`],
    ['accent', '1AbCdEfGhIjKlé'],
    ['trop court', '1AbCdEfGh'],
    ['trop long', 'a'.repeat(129)],
    ['vide', ''],
  ])('identifiants malformés : aucun lien [%s]', (_case, id) => {
    expect(isDriveId(id)).toBe(false)
    expect(driveOpenUrl(id)).toBeNull()
  })

  it('les bornes du motif sont acceptées', () => {
    expect(driveOpenUrl('a'.repeat(10))).not.toBeNull()
    expect(driveOpenUrl('a'.repeat(128))).not.toBeNull()
  })
})

describe('parseFolderInput (lien ou identifiant collé)', () => {
  it.each([
    [FOLDER_ID, FOLDER_ID],
    [`  ${FOLDER_ID}\n`, FOLDER_ID],
    [`https://drive.google.com/drive/folders/${FOLDER_ID}`, FOLDER_ID],
    [`https://drive.google.com/drive/u/1/folders/${FOLDER_ID}?usp=sharing#x`, FOLDER_ID],
    [`https://drive.google.com/open?id=${FOLDER_ID}`, FOLDER_ID],
  ])("%s : l'identifiant seul", (text, expected) => {
    expect(parseFolderInput(text)).toBe(expected)
  })

  it.each([
    '',
    'Contrats partagés',
    `https://attaquant.example/drive/folders/${FOLDER_ID}`,
    `https://drive.google.com.attaquant.example/drive/folders/${FOLDER_ID}`,
    `http://drive.google.com/drive/folders/${FOLDER_ID}`,
    'https://drive.google.com/drive/folders/court',
    'https://drive.google.com/drive/folders/1Folder%2F..%2Fetc',
    `https://drive.google.com/file/d/${FOLDER_ID}/view`,
    'https://drive.google.com/drive/my-drive',
    `javascript:alert('${FOLDER_ID}')`,
  ])('%s : refusé', (text) => {
    expect(parseFolderInput(text)).toBeNull()
  })
})
