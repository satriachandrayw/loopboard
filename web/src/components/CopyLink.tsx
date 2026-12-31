import { Check, Link2 } from 'lucide-react'
import { useCopy } from '../useCopy'

const WORDS = { idle: 'Copy link', copied: 'Copied', failed: 'Copy failed' }

// Copies the page's readable link (loopboard#120): the installed app has no address bar to copy it from.
// On a phone's epic page it is the icon alone, a tick once copied (taskDetail.css).
export default function CopyLink({ href }: { href: string }) {
  const [state, copy] = useCopy()
  const Icon = state === 'copied' ? Check : Link2
  return (
    <button type="button" className={`tp-board tp-copy ${state}`} aria-label="Copy link"
      onClick={() => void copy(`${window.location.origin}/${href}`)}>
      <Icon aria-hidden="true" /><span role="status">{WORDS[state]}</span>
    </button>
  )
}
