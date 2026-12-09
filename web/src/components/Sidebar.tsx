import { useEffect, useState } from 'react'
import { ChevronDown, ChevronRight, Clock, Inbox, LayoutGrid, Monitor, Moon, Sun } from 'lucide-react'
import type { MouseEvent } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { epicHref } from '../format'
import { navHref } from '../nav'
import type { Route } from '../nav'
import { setProject } from '../project'
import { getTheme, setTheme } from '../theme'
import type { Theme } from '../theme'
import type { Nav, NavProject } from '../useNav'

const OPEN_KEY = 'loopboard.nav.open'
// Open epics listed under a project before `+ n more`.
const SHOWN = 5

function readOpen(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(OPEN_KEY) ?? '[]')
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === 'string') : []
  } catch {
    return []
  }
}

const row = 'flex h-7 items-center gap-2 rounded-md px-2 text-sm hover:bg-accent hover:no-underline'
const on = 'bg-accent font-medium text-accent-foreground'

function Count({ n, you }: { n: number | null; you?: boolean }) {
  if (n === null) return null
  return <span className={cn('ml-auto text-xs tabular-nums text-muted-foreground', you && n > 0 && 'text-you')}>{n}</span>
}

function Epics({ p, route }: { p: NavProject; route: Route }) {
  const [group, setGroup] = useState<'parked' | 'done' | null>(null)
  const open = p.epics.filter((e) => e.column !== 'backlog' && e.column !== 'done')
  const parked = p.epics.filter((e) => e.column === 'backlog')
  const done = p.epics.filter((e) => e.column === 'done')
  const toggle = (g: 'parked' | 'done') => setGroup(group === g ? null : g)
  const epicLink = (key: string, title: string, href: string, current: boolean) => (
    <li key={key}>
      <a href={href} className={cn(row, 'h-7 pl-6', current && on)} aria-current={current ? 'page' : undefined}
        onClick={() => setProject(p.key)}>
        <span className="font-mono text-[11px] text-muted-foreground">{key}</span>{' '}
        <span className="min-w-0 truncate">{title}</span>
      </a>
    </li>
  )
  const groupButton = (g: 'parked' | 'done', label: string, n: number) =>
    n > 0 && (
      <li>
        <button type="button" aria-expanded={group === g} onClick={() => toggle(g)}
          className={cn(row, 'w-full pl-6 text-muted-foreground')}>
          <span>{label}</span>{' '}
          <Count n={n} />
        </button>
      </li>
    )
  return (
    <ul className="mb-1">
      {p.open === 0 && <li className="px-2 pl-6 text-xs text-muted-foreground">No open epics.</li>}
      {open.slice(0, SHOWN).map((e) =>
        epicLink(e.key, e.title, navHref({ screen: 'board', project: p.key, epic: e.key }),
          route.screen === 'board' && route.epic === e.key))}
      {open.length > SHOWN && (
        <li>
          <a href={navHref({ screen: 'board', project: p.key })} className={cn(row, 'pl-6 text-muted-foreground')}
            onClick={() => setProject(p.key)}>
            {`+ ${open.length - SHOWN} more`}
          </a>
        </li>
      )}
      {groupButton('parked', 'Backlog', p.parked)}
      {group === 'parked' && parked.map((e) => epicLink(e.key, e.title, epicHref(e.key), route.screen === 'epic' && route.key === e.key))}
      {groupButton('done', 'Done (7 d)', p.done)}
      {group === 'done' && done.map((e) => epicLink(e.key, e.title, epicHref(e.key), route.screen === 'epic' && route.key === e.key))}
    </ul>
  )
}

function Tree({ projects, route }: { projects: NavProject[]; route: Route }) {
  const [open, setOpen] = useState<string[]>(readOpen)
  const save = (next: string[]) => {
    setOpen(next)
    localStorage.setItem(OPEN_KEY, JSON.stringify(next))
  }
  // The URL's project starts expanded.
  useEffect(() => {
    if (route.project && !readOpen().includes(route.project)) save([...readOpen(), route.project])
  }, [route.project])
  const toggle = (key: string) => save(open.includes(key) ? open.filter((k) => k !== key) : [...open, key])
  return (
    <ul>
      {projects.map((p) => {
        const expanded = open.includes(p.key)
        const current = route.screen === 'board' && route.project === p.key && !route.epic
        return (
          <li key={p.key}>
            <div className="flex items-center">
              <button type="button" aria-label={`${expanded ? 'Collapse' : 'Expand'} ${p.name}`} aria-expanded={expanded}
                className="flex size-7 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-accent"
                onClick={() => toggle(p.key)}>
                {expanded ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
              </button>
              <a href={navHref({ screen: 'board', project: p.key })} className={cn(row, 'min-w-0 flex-1', current && on)}
                aria-current={current ? 'page' : undefined}
                onClick={() => {
                  setProject(p.key)
                  if (!expanded) save([...open, p.key])
                }}>
                <span className="min-w-0 truncate">{p.name}</span>{' '}
                <Count n={p.open} />
              </a>
            </div>
            {expanded && <Epics p={p} route={route} />}
          </li>
        )
      })}
    </ul>
  )
}

const THEMES: { value: Theme; label: string; icon: typeof Sun }[] = [
  { value: 'system', label: 'System', icon: Monitor },
  { value: 'light', label: 'Light', icon: Sun },
  { value: 'dark', label: 'Dark', icon: Moon },
]

function ThemeToggle() {
  const [theme, set] = useState<Theme>(getTheme)
  return (
    <div role="group" aria-label="Theme" className="flex rounded-md border p-0.5">
      {THEMES.map(({ value, label, icon: Icon }) => (
        <Button key={value} type="button" variant={theme === value ? 'secondary' : 'ghost'} size="xs"
          className="flex-1" aria-pressed={theme === value}
          onClick={() => { setTheme(value); set(value) }}>
          <Icon aria-hidden="true" />
          <span>{label}</span>
        </Button>
      ))}
    </div>
  )
}

interface Props {
  nav: Nav
  route: Route
  // Called when a link inside is followed (the phone drawer closes).
  onNavigate?: () => void
}

export default function Sidebar({ nav, route, onNavigate }: Props) {
  const link = (screen: Route['screen'], href: string, label: string, Icon: typeof Inbox, n: number | null, current: boolean,
    click?: (e: MouseEvent) => void) => (
    <a href={href} className={cn(row, current && on)} aria-current={current ? 'page' : undefined} onClick={click}>
      <Icon className="size-4 text-muted-foreground" aria-hidden="true" />
      <span>{label}</span>{' '}
      <Count n={n} you={screen === 'inbox'} />
    </a>
  )
  return (
    <div className="flex h-full min-h-0 flex-col gap-3 p-3"
      onClick={(e) => { if ((e.target as HTMLElement).closest('a')) onNavigate?.() }}>
      <a href="#/board" className="px-2 font-bold hover:no-underline">◎ loopboard</a>
      <nav aria-label="Main" className="flex flex-col gap-0.5">
        {link('inbox', navHref({ screen: 'inbox' }), 'Inbox', Inbox, nav.inbox, route.screen === 'inbox')}
        {link('board', navHref({ screen: 'board' }), 'All work', LayoutGrid, null,
          route.screen === 'board' && !route.project && !route.epic, () => setProject(''))}
        {link('stalled', navHref({ screen: 'stalled' }), 'Stalled', Clock, nav.stalled, route.screen === 'stalled')}
      </nav>
      <nav aria-label="Projects" className="min-h-0 flex-1 overflow-y-auto">
        <h2 className="px-2 pb-1 text-xs font-medium text-muted-foreground">Projects</h2>
        {nav.projects && <Tree projects={nav.projects} route={route} />}
      </nav>
      <ThemeToggle />
    </div>
  )
}
