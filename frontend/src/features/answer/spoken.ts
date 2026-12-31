import { withoutSources } from './withoutSources'

/** What is heard of an answer (spec 050, FR-10): its words, neither its marks nor its codes. */
export function spokenParts(text: string, citationNumbers: readonly number[]): string[] {
  return withoutSources(text, citationNumbers)
    .replace(/^(```|~~~).*?^\1[^\n]*$/gms, '')
    .replace(/^\s*\|?[\s:|-]*-{3}[\s:|-]*$/gm, '')
    .replace(/!?\[([^\]]*)\]\([^)]*\)/g, '$1')
    .split('\n')
    .map((line) =>
      line
        .replace(/^\s*(?:#{1,6}|>|[-*+]|\d+[.)])\s+/, '')
        .replace(/^\s*\||\|\s*$/g, '')
        .replace(/\s*\|\s*/g, ', ')
        .replace(/[*_`$]+/g, '')
        .trim(),
    )
    .filter((line) => /[\p{L}\p{N}]/u.test(line))
}
