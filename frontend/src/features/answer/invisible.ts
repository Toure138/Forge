/**
 * What the screen shows as nothing or as a space: spaces, controls, characters that change the
 * reading direction or have no width, letters without a drawing. A set to put between brackets in
 * a regular expression with the flag `u`.
 */
export const UNSEEN = String.raw`\s\p{C}\p{Default_Ignorable_Code_Point}\u2800`

/** Joins the parts of one emoji: seen by its result, as in « 👩‍💻 ». */
const PART_OF_EMOJI = String.raw`(?<=[\p{Extended_Pictographic}\p{Emoji_Modifier}\ufe0f])[\u200d\ufe0f]`

/**
 * What a code can hide (FR-14): a change of the reading direction, a character without width or
 * without a drawing, a control character. Tabs and line ends are not hidden.
 */
const HIDDEN = new RegExp(
  String.raw`(?!${PART_OF_EMOJI})(?![\t\n])[\p{Default_Ignorable_Code_Point}\p{Cc}\u2028\u2029\u2800]`,
  'gu',
)

/** A part of a text: as written, or the name of a hidden character (« U+202E »). */
export interface Piece {
  text: string
  hidden: boolean
}

export function hiddenMadeVisible(text: string): Piece[] {
  const pieces: Piece[] = []
  let last = 0
  for (const { 0: char, index } of text.matchAll(HIDDEN)) {
    if (index > last) pieces.push({ text: text.slice(last, index), hidden: false })
    const code = (char.codePointAt(0) ?? 0).toString(16).toUpperCase().padStart(4, '0')
    pieces.push({ text: `U+${code}`, hidden: true })
    last = index + char.length
  }
  if (last < text.length) pieces.push({ text: text.slice(last), hidden: false })
  return pieces
}
