import { useState, type ReactNode } from 'react'
import { GitMerge, GitPullRequest } from 'lucide-react'
import { prBar, prTag, PR_TONES, type PrTag } from '../brief'
import type { TaskLink, TaskPending } from '../types'
import Panel from './Panel'

// `#453` from `acme/app#453`; the external id when it has no number.
const prNumber = (l: TaskLink) => (/#(\d+)$/.exec(l.external_id)?.[1] ? `#${/#(\d+)$/.exec(l.external_id)![1]}` : l.external_id)

function PrRow({ l, tag, actions }: { l: TaskLink; tag: PrTag; actions?: ReactNode }) {
  const merged = !!l.merged_at
  const Icon = merged ? GitMerge : GitPullRequest
  const title = <><span className="pr-num">{prNumber(l)}</span>{' '}{l.title}</>
  return (
    <li className="pr-row">
      <div className="pr-line">
        <Icon className={`pr-icon tone-${tag.tone}`} aria-hidden="true" />
        <span className="pr-title">
          {l.url ? <a href={l.url} target="_blank" rel="noopener noreferrer">{title}</a> : title}
        </span>
        <span className={`prtag tone-${tag.tone}`}>{tag.word}</span>
      </div>
      {actions && <div className="pr-actions">{actions}</div>}
    </li>
  )
}

// Pull requests (design § The task page, 5): one row per PR that still needs something, the live ones folded
// behind one line, closed unmerged PRs left out. A PR waiting on the owner carries his review actions on its row.
export default function PrList({ links, review, sent = [] }: {
  links: TaskLink[]; review?: { pr: string; actions: ReactNode } | null
  sent?: TaskPending[] // his Merge, Close or Send back still with the agent (loopboard#57): their PRs' tags say so
}) {
  const [showLive, setShowLive] = useState(false)
  const bar = prBar(links, sent)
  if (!bar) return null
  const tagged = links.map((l) => ({ l, tag: prTag(l, sent) })).filter((x): x is { l: TaskLink; tag: PrTag } => x.tag !== null)
  const byTone = (a: { tag: PrTag; l: TaskLink }, b: { tag: PrTag; l: TaskLink }) =>
    PR_TONES.indexOf(a.tag.tone) - PR_TONES.indexOf(b.tag.tone) || b.l.last_activity_at - a.l.last_activity_at
  const open = tagged.filter((x) => x.tag.tone !== 'live').sort(byTone)
  const live = tagged.filter((x) => x.tag.tone === 'live').sort(byTone)
  const reviewRow = review ? tagged.find((x) => x.l.ref === review.pr) : undefined
  const row = (x: { l: TaskLink; tag: PrTag }) =>
    <PrRow key={x.l.id} l={x.l} tag={x.tag} actions={reviewRow === x ? review!.actions : undefined} />
  return (
    <Panel title="Pull requests" aside={bar.label} className="td-prs">
      {(open.length > 0 || showLive) && (
        <ul className="pr-list">
          {open.map(row)}
          {showLive && live.map(row)}
        </ul>
      )}
      {review && !reviewRow && <div className="pr-actions pr-actions-loose">{review.actions}</div>}
      {live.length > 0 && (
        <button type="button" className="panel-more" aria-expanded={showLive} onClick={() => setShowLive(!showLive)}>
          {showLive ? 'Hide live PRs' : `${live.length} live PR${live.length === 1 ? '' : 's'} · show`}
        </button>
      )}
    </Panel>
  )
}
