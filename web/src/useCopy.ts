import { useEffect, useRef, useState } from 'react'

export type CopyState = 'idle' | 'copied' | 'failed'

// Puts text on the clipboard and says for 2 seconds what came of it.
export function useCopy(): [CopyState, (text: string) => Promise<void>] {
  const [state, setState] = useState<CopyState>('idle')
  // The 2-second reset timer starts in the same step as the label change (not in an effect that
  // runs after the render), so the label and its timer always appear together.
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  const show = (next: 'copied' | 'failed') => {
    clearTimeout(timer.current)
    setState(next)
    timer.current = setTimeout(() => setState('idle'), 2000)
  }
  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      show('copied')
    } catch {
      show('failed') // no clipboard (plain http) or permission refused
    }
  }
  return [state, copy]
}
