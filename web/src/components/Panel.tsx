import type { ReactNode } from 'react'

// The one panel style of the task page (design § One panel style): 1 px border, 10 px radius, the panel
// background, and its heading inside as the first line with a rule under it. `tone="you"` is the question card's
// amber border, the only amber panel. `label` names the region when the heading is not plain text.
export default function Panel({ title, aside, children, tone, label, className }: {
  title: ReactNode
  aside?: ReactNode
  children?: ReactNode
  tone?: 'you'
  label?: string
  className?: string
}) {
  const cls = ['panel', tone === 'you' ? 'panel-you' : '', className ?? ''].filter(Boolean).join(' ')
  return (
    <section className={cls} aria-label={label ?? (typeof title === 'string' ? title : undefined)}>
      <header className="panel-h">
        <h2 className="panel-t">{title}</h2>
        {aside != null && aside !== false && <span className="panel-aside">{aside}</span>}
      </header>
      {children}
    </section>
  )
}
