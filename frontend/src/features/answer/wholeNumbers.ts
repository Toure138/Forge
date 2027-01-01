/** « 61 800 » is never cut across two lines: on the screen only, a copy takes the answer itself. */
export function wholeNumbers(text: string): string {
  return text.replace(/(?<=(?<!\d)\d{1,3}(?: \d{3})*) (?=\d{3}(?!\d))/g, '\u00a0')
}
