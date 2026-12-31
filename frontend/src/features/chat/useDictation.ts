import { useEffect, useRef, useState } from 'react'

const LANGUAGE = 'fr-FR'

/** What is used of the recognition of the browser, which TypeScript does not describe yet. */
interface Recognition extends EventTarget {
  lang: string
  continuous: boolean
  processLocally: boolean
  start: () => void
  stop: () => void
  abort: () => void
  onresult: ((event: RecognitionResult) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
}
interface RecognitionResult {
  resultIndex: number
  results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }>
}
interface RecognitionClass {
  new (): Recognition
  available?: (options: { langs: string[]; processLocally: boolean }) => Promise<string>
}

/** The usual recognition sends the voice to the maker of the browser: only this one is taken. */
async function onThisDevice(): Promise<RecognitionClass | null> {
  const found = (window as { SpeechRecognition?: RecognitionClass }).SpeechRecognition
  if (found?.available === undefined || !('processLocally' in found.prototype)) return null
  const state = await found.available({ langs: [LANGUAGE], processLocally: true })
  // « downloadable » would fetch a model: never without the person asking for it.
  return state === 'available' ? found : null
}

/**
 * Dictation (spec 050, FR-9), when the browser recognizes French on the device; otherwise null.
 * What is heard goes to `onText`, to be read before it is sent.
 */
export function useDictation(onText: (text: string) => void) {
  const [Recognizer, setRecognizer] = useState<{ make: RecognitionClass } | null>(null)
  const [isListening, setIsListening] = useState(false)
  const [isRefused, setIsRefused] = useState(false)
  const running = useRef<Recognition | null>(null)
  const given = useRef(onText)
  useEffect(() => {
    given.current = onText
  })

  useEffect(() => {
    let mounted = true
    onThisDevice().then(
      (make) => mounted && setRecognizer(make && { make }),
      () => undefined,
    )
    return () => {
      mounted = false
      running.current?.abort()
    }
  }, [])

  if (Recognizer === null) return null
  return {
    isListening,
    /** The microphone was refused, or is missing. */
    isRefused,
    stop: () => running.current?.stop(),
    /** Nothing more is written: the message has left. */
    drop: () => {
      if (running.current !== null) running.current.onresult = null
      running.current?.abort()
    },
    start: () => {
      const one = new Recognizer.make()
      one.lang = LANGUAGE
      one.processLocally = true
      one.continuous = true
      one.onresult = ({ resultIndex, results }) => {
        for (let i = resultIndex; i < results.length; i++) {
          if (results[i].isFinal) given.current(results[i][0].transcript.trim())
        }
      }
      one.onerror = ({ error }) => setIsRefused(error !== 'aborted' && error !== 'no-speech')
      one.onend = () => {
        running.current = null
        setIsListening(false)
      }
      running.current = one
      setIsRefused(false)
      setIsListening(true)
      one.start()
    },
  }
}
