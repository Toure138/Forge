import { DEFAULT_ORIGIN } from './manifest'

/** Set by `vite.extension.config.ts`, from `FORGE_ORIGIN`. */
const built: unknown = import.meta.env.FORGE_ORIGIN

export const FORGE_ORIGIN = typeof built === 'string' ? built : DEFAULT_ORIGIN
