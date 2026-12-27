import { askedInText } from '../decisionCopy'
import { topicHref, useTopicUrlBase } from '../topicLinks'
import type { Decision } from '../types'
import Via from './Via'

// Where a decision was asked, as one source line (an Orca chat or worker, a Telegram topic, a job). Nothing when
// the place is not known: never a guess. A Telegram topic links to the topic when the Worker gives the link's start
// (LOOPBOARD-181), or when its source gave the address; an Orca chat, worker or job has no web address, so its line stays text.
// A question that came through the gateway adds the record it is about, one tap away, and the mark.
export default function AskedIn({ decision: d, className = 'dctx-src' }: { decision: Decision; className?: string }) {
  const place = d.asked_in
  const at = d.answer_at?.gateway ? d.answer_at : null
  const topic = place?.topic ?? null
  const base = useTopicUrlBase(!!topic)
  const text = place ? askedInText(place, at?.source) : null
  if (!text && !at) return null
  const href = place?.url ?? topicHref(base, topic)
  return (
    <p className={className}>
      {text && (href ? <a href={href} target="_blank" rel="noopener noreferrer">{text} ↗</a> : text)}
      {at && <Via at={at} after={!!text} />}
    </p>
  )
}
