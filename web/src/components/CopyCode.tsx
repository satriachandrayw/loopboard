import { useEffect, useRef, useState } from 'react'

// The reply code in a monospace chip and a Copy button that copies exactly that code.
export default function CopyCode({ code }: { code: string }) {
  const [state, setState] = useState<'idle' | 'copied' | 'failed'>('idle')
  // The 2-second reset timer starts in the same step as the label change (not in an effect that
  // runs after the render), so the label and its timer always appear together.
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  const show = (next: 'copied' | 'failed') => {
    clearTimeout(timer.current)
    setState(next)
    timer.current = setTimeout(() => setState('idle'), 2000)
  }
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(code)
      show('copied')
    } catch {
      show('failed') // no clipboard (plain http) or permission refused
    }
  }
  return (
    <>
      <code className="code">{code}</code>
      <button type="button" className="copy" onClick={() => void copy()} aria-label={`Copy ${code}`}>
        {state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : 'Copy'}
      </button>
    </>
  )
}
