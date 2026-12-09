import { X } from 'lucide-react'
import { navHref } from '../nav'
import { setProject } from '../project'
import type { Project } from '../types'

interface Props {
  screen: 'board' | 'stalled'
  project: string
  epic?: string
  epicTitle?: string | null
  projects: Project[] | null
}

// The filter in force: `Project ×`, or `Project › Epic ×` (clears the epic only).
export default function Breadcrumb({ screen, project, epic = '', epicTitle, projects }: Props) {
  if (!project) return null
  const name = projects?.find((p) => p.key === project)?.name ?? project
  const go = (href: string) => { window.location.hash = href }
  const clear = (label: string, onClick: () => void) => (
    <button type="button" aria-label={label} onClick={onClick}
      className="ml-1 inline-flex size-5 items-center justify-center rounded text-muted-foreground hover:bg-accent">
      <X className="size-3" aria-hidden="true" /><span className="sr-only">×</span>
    </button>
  )
  return (
    <nav aria-label="Filter" className="flex items-center gap-1 px-4 pt-3 text-sm">
      {epic ? (
        <>
          <span>{`${name} › ${epicTitle || epic}`}</span>
          {clear('Clear epic filter', () => go(navHref({ screen: 'board', project })))}
        </>
      ) : (
        <>
          <span>{name}</span>
          {clear('Clear project filter', () => { setProject(''); go(navHref({ screen })) })}
        </>
      )}
    </nav>
  )
}
