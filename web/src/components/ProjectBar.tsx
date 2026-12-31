import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { ChevronDown, ChevronRight, Layers, X } from 'lucide-react'
import { epicHref } from '../format'
import { projectBadgeColor } from '../labelColor'
import { navHref } from '../nav'
import { useProjects } from '../project'
import { COLUMN_WORDS, epicsInOrder, OPEN_COLUMNS, progressWords } from '../projectNav'
import { useApi } from '../useApi'
import type { ProjectEpic, ProjectEpicsResponse } from '../types'
import { ThemeToggle } from './Sidebar'

// A list that opens over the page under the bar (navigation D2): a dimmed page behind it, closed by its own close
// button, a tap outside or Escape.
function Over({ label, side, onClose, children }: { label: string; side: 'left' | 'right'; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLElement>(null)
  useEffect(() => {
    ref.current?.focus()
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <>
      <div className="pb-scrim" aria-hidden="true" onClick={onClose} />
      <section ref={ref} className={`pb-over pb-${side}`} role="dialog" aria-label={label} tabIndex={-1}>
        {children}
      </section>
    </>
  )
}

const Close = ({ onClose }: { onClose: () => void }) => (
  <button type="button" className="pb-close" aria-label="Close" onClick={onClose}><X aria-hidden="true" /></button>
)

// One epic: its title on one line, then its progress, and "n on you" (amber) or "Stalled" (red) only when they
// apply; an epic that is not open says its column instead.
function EpicRow({ e, onGo }: { e: ProjectEpic; onGo: () => void }) {
  const open = OPEN_COLUMNS.has(e.column)
  return (
    <li>
      <a className="el-row" href={epicHref(e.key, e.title)} onClick={onGo} title={`${e.key}: ${e.title}`}>
        <span className="el-body">
          <span className="el-title">{e.title}</span>
          <span className="el-line">
            <span>{progressWords(e.progress)}</span>
            {!open && <span className="el-col">{COLUMN_WORDS[e.column] ?? e.column}</span>}
            {open && e.on_you > 0 && <span className="el-pill el-you">{`${e.on_you} on you`}</span>}
            {open && e.stalled && <span className="el-pill el-red">Stalled</span>}
          </span>
        </span>
        <ChevronRight className="el-chev" aria-hidden="true" />
      </a>
    </li>
  )
}

// The project's epics (D2): the open ones, then every other one behind "Show all n". No filter, no grouping.
function EpicsList({ project, name, onClose }: { project: string; name: string; onClose: () => void }) {
  const [all, setAll] = useState(false)
  const { data, error } = useApi<ProjectEpicsResponse>(`/api/projects/${encodeURIComponent(project)}/epics`,
    'Could not load the epics.')
  const epics = Array.isArray(data?.epics) ? data.epics : []
  const open = data?.open ?? 0
  const shown = epicsInOrder(epics, all)
  return (
    <Over label="Epics" side="right" onClose={onClose}>
      <header className="pb-over-h">
        <h2 className="pb-over-t">{data ? `${data.project.name || name} epics · ${open} open` : `${name} epics`}</h2>
        {epics.length > open && (
          <button type="button" className="pb-link" onClick={() => setAll(!all)}>
            {all ? `Show open ${open}` : `Show all ${epics.length}`}
          </button>
        )}
        <Close onClose={onClose} />
      </header>
      {error && <p className="error pb-none" role="alert">{error}</p>}
      {data && !shown.length && <p className="pb-none">No open epics.</p>}
      <ul className="el-list">
        {shown.map((e) => <EpicRow key={e.key} e={e} onGo={onClose} />)}
      </ul>
    </Over>
  )
}

// The projects (D2's picker): each opens the same screen for that project; the theme sits at its foot.
export function Picker({ project, screen, onClose }: { project: string; screen: 'status' | 'board' | 'not-live'; onClose: () => void }) {
  const projects = useProjects()
  return (
    <Over label="Projects" side="left" onClose={onClose}>
      <header className="pb-over-h">
        <h2 className="pb-over-t">Projects</h2>
        <Close onClose={onClose} />
      </header>
      <ul className="el-list">
        {(projects ?? []).map((p) => (
          <li key={p.key}>
            <a className="el-row pk-row" href={navHref({ screen, project: p.key })} onClick={onClose}
              aria-current={p.key === project ? 'page' : undefined}>
              <span className="pk-badge" style={{ background: projectBadgeColor(p.key) }} aria-hidden="true">{p.name[0]}</span>
              <span className="el-title">{p.name}</span>
            </a>
          </li>
        ))}
      </ul>
      <div className="pb-foot"><ThemeToggle /></div>
    </Over>
  )
}

// The slim bar of a project screen (navigation D2, GitHub issue #41): the project picker on the left and one
// Epics button on the right, nothing else.
export default function ProjectBar({ project, name, screen }: { project: string; name?: string; screen: 'status' | 'board' | 'not-live' }) {
  const [open, setOpen] = useState<'picker' | 'epics' | null>(null)
  const close = useCallback(() => setOpen(null), [])
  const label = name || project
  return (
    <nav className="pbar" aria-label="Project">
      <button type="button" className="pb-pick" aria-haspopup="dialog" aria-expanded={open === 'picker'}
        onClick={() => setOpen(open === 'picker' ? null : 'picker')}>
        <span className="pb-name">{label}</span><ChevronDown aria-hidden="true" />
      </button>
      <button type="button" className={`pb-epics${open === 'epics' ? ' on' : ''}`} aria-haspopup="dialog"
        aria-expanded={open === 'epics'} onClick={() => setOpen(open === 'epics' ? null : 'epics')}>
        <Layers aria-hidden="true" />Epics
      </button>
      {open === 'epics' && <EpicsList project={project} name={label} onClose={close} />}
      {open === 'picker' && <Picker project={project} screen={screen} onClose={close} />}
    </nav>
  )
}
