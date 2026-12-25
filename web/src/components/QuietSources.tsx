import { TriangleAlert } from 'lucide-react'
import { nowSeconds } from '../format'
import { navHref } from '../nav'
import { nameList, quietFor, quietLines, quietSources, quietText, useSources } from '../sources'
import type { TaskView } from '../types'

// The bar on the board while a source is quiet; nothing at all otherwise.
export function QuietBar() {
  const quiet = quietSources(useSources())
  if (!quiet.length) return null
  return (
    <div className="quiet-bar" role="status">
      <TriangleAlert aria-hidden="true" />
      <div>{quietLines(quiet, nowSeconds()).map((l) => <p key={l}>{l}</p>)}</div>
      <a href={navHref({ screen: 'sources' })}>See why</a>
    </div>
  )
}

type MarkTask = Pick<TaskView, 'status' | 'links_summary'>

// The small mark on an open task of a quiet source. It names the source, since a touch screen shows no title.
export function QuietMark({ task }: { task: MarkTask }) {
  const quiet = quietFor(task, useSources())
  if (!quiet.length) return null
  return (
    <span className="quiet-mark" title={quiet.map((s) => quietText(s, nowSeconds())).join(' ')}>
      <TriangleAlert aria-hidden="true" />{`${nameList(quiet)} may be out of date`}
    </span>
  )
}

// The same on the task's own page, in full.
export function QuietNote({ task }: { task: MarkTask }) {
  const quiet = quietFor(task, useSources())
  if (!quiet.length) return null
  return (
    <p className="quiet-note"><TriangleAlert aria-hidden="true" />{quiet.map((s) =>
      quietText(s, nowSeconds()).replace('Its tasks', 'This task')).join(' ')}</p>
  )
}
