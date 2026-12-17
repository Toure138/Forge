import { useCallback, useEffect, useState } from 'react'
import { type DriveFolder, type DriveFolderLocation, listDriveFolders } from '../../lib/api'

export type DriveRoot = Exclude<DriveFolderLocation, 'folder'>

/** Where the picker is: a root of my Drive, then the folders opened from it. */
export interface DrivePlace {
  root: DriveRoot
  trail: readonly DriveFolder[]
}

export type DriveFoldersState =
  | { status: 'loading' }
  | { status: 'error'; error: unknown }
  | { status: 'ready'; folders: DriveFolder[] }

/**
 * The folders that I can open in Drive (FR-60), one place at a time, read by the server with my
 * own token. Going elsewhere abandons the list still on its way.
 */
export function useDriveFolders() {
  const [place, setPlace] = useState<DrivePlace>({ root: 'my_drive', trail: [] })
  const [state, setState] = useState<DriveFoldersState>({ status: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    const folder = place.trail.at(-1)
    const listing =
      folder === undefined
        ? listDriveFolders(place.root, undefined, controller.signal)
        : listDriveFolders('folder', folder.id, controller.signal)
    listing
      .then(({ folders }) => {
        if (!controller.signal.aborted) setState({ status: 'ready', folders })
      })
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ status: 'error', error })
      })
    return () => controller.abort()
  }, [place])

  const go = useCallback((next: DrivePlace) => {
    setState({ status: 'loading' })
    setPlace(next)
  }, [])

  return {
    place,
    state,
    openRoot: (root: DriveRoot) => go({ root, trail: [] }),
    openFolder: (folder: DriveFolder) => go({ ...place, trail: [...place.trail, folder] }),
    openParent: () => go({ ...place, trail: place.trail.slice(0, -1) }),
    retry: () => go({ ...place }),
  }
}
