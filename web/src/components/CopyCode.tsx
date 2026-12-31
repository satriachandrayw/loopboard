import { useCopy } from '../useCopy'

// The reply code in a monospace chip and a Copy button that copies exactly that code.
export default function CopyCode({ code }: { code: string }) {
  const [state, copy] = useCopy()
  return (
    <>
      <code className="code">{code}</code>
      <button type="button" className="copy" onClick={() => void copy(code)} aria-label={`Copy ${code}`}>
        {state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : 'Copy'}
      </button>
    </>
  )
}
