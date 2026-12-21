import { askedInText } from '../decisionCopy'
import { topicHref, useTopicUrlBase } from '../topicLinks'
import type { Decision } from '../types'

// Where a decision was asked, as one source line (an Orca chat or worker, a Telegram topic, a job). Nothing when
// the place is not known: never a guess. A Telegram topic links to the topic when the Worker gives the link's start
// (LOOPBOARD-181); an Orca chat, worker or job has no web address, so its line stays text.
export default function AskedIn({ decision: d, className = 'dctx-src' }: { decision: Decision; className?: string }) {
  const place = d.asked_in
  const topic = place?.kind === 'telegram' ? place.topic ?? null : null
  const base = useTopicUrlBase(!!topic)
  const text = place ? askedInText(place) : null
  if (!text) return null
  const href = topicHref(base, topic)
  return (
    <p className={className}>
      {href ? <a href={href} target="_blank" rel="noopener noreferrer">{text} ↗</a> : text}
    </p>
  )
}
