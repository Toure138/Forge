import { type AnswerBlock, NOTHING_SETTLED, readFrom } from './readAnswer'

/**
 * Reads an answer again and again while it arrives, only from the last place where nothing written
 * after can change what is before (spec 025, plan P9): the time of a chunk no longer grows with the
 * answer. It gives what `readAnswer` gives for the same text; a finished answer is read whole.
 */
export function growingAnswer(): (text: string) => readonly AnswerBlock[] {
  let settled = NOTHING_SETTLED
  return (text) => {
    // Another text, or a draft written again from its start.
    if (!text.startsWith(settled.text)) settled = NOTHING_SETTLED
    const read = readFrom(text, [], settled)
    settled = read.settled
    return read.blocks
  }
}
