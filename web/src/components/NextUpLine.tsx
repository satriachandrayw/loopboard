import { nextUpLine } from '../nextUp'
import type { NextUp } from '../types'

// The Next step line of an epic (its own page, and the task page's epic line): absent when the epic has nothing next.
export default function NextUpLine({ next, label }: { next: NextUp | null | undefined; label: string }) {
  if (!next) return null
  const l = nextUpLine(next)
  return (
    <p className="td-next">
      <b>{label}</b>{' '}
      <a href={l.href} title={l.text} {...(l.external ? { target: '_blank', rel: 'noreferrer' } : {})}>{l.text}</a>
    </p>
  )
}
