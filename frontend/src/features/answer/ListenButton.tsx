import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { QUIET_BUTTON } from '../agents/styles'
import { spokenParts } from './spoken'

/** A French voice of this device: one at a distance would send the answer to someone else. */
function localVoice(): SpeechSynthesisVoice | null {
  if (!('speechSynthesis' in window)) return null
  return (
    window.speechSynthesis
      .getVoices()
      .find((voice) => voice.localService && /^fr\b/i.test(voice.lang)) ?? null
  )
}

/** The browser finds its voices after the page is shown. */
function onVoices(changed: () => void): () => void {
  if (!('speechSynthesis' in window)) return () => {}
  const { speechSynthesis } = window
  speechSynthesis.addEventListener('voiceschanged', changed)
  return () => speechSynthesis.removeEventListener('voiceschanged', changed)
}

interface Props {
  text: string
  citationNumbers: readonly number[]
}

/** « Écouter » a finished answer (spec 050, FR-10); nothing without a voice of the device. */
export function ListenButton({ text, citationNumbers }: Props) {
  const voice = useSyncExternalStore(onVoices, localVoice)
  const [isSpeaking, setIsSpeaking] = useState(false)
  /** Another number: what was being said is no longer ours. */
  const turn = useRef(0)
  const speaking = useRef(false)

  const say = (value: boolean) => {
    speaking.current = value
    setIsSpeaking(value)
  }
  useEffect(
    () => () => {
      if (speaking.current) window.speechSynthesis.cancel()
    },
    [],
  )
  if (voice === null) return null

  const listen = () => {
    const mine = ++turn.current
    window.speechSynthesis.cancel() // another answer may be being read
    if (isSpeaking) {
      say(false)
      return
    }
    const parts = spokenParts(text, citationNumbers)
    if (parts.length === 0) return
    say(true)
    const over = () => {
      if (turn.current === mine) say(false)
    }
    parts.forEach((part, i) => {
      const said = new SpeechSynthesisUtterance(part)
      said.voice = voice
      said.lang = voice.lang
      said.onerror = over
      if (i === parts.length - 1) said.onend = over
      window.speechSynthesis.speak(said)
    })
  }

  return (
    <button type="button" onClick={listen} className={QUIET_BUTTON}>
      {isSpeaking ? 'Arrêter la lecture' : 'Écouter'}
    </button>
  )
}
