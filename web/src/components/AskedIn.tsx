import { askedInText } from '../decisionCopy'
import type { Decision } from '../types'

// Where a decision was asked, as one source line (an Orca chat or worker, a Telegram topic, a job). Nothing when
// the place is not known: never a guess.
export default function AskedIn({ decision: d, className = 'dctx-src' }: { decision: Decision; className?: string }) {
  const text = d.asked_in ? askedInText(d.asked_in) : null
  return text ? <p className={className}>{text}</p> : null
}
