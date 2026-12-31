import { Fragment, useState } from 'react'
import { Bot, Clock, Inbox, LayoutGrid, Monitor, Moon, Package, Plug, Sun } from 'lucide-react'
import type { MouseEvent } from 'react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { projectBadgeColor } from '../labelColor'
import { navHref } from '../nav'
import type { Route } from '../nav'
import { usePlugins } from '../plugins/on'
import { setProject } from '../project'
import { getTheme, setTheme } from '../theme'
import type { Theme } from '../theme'
import { anyReported, quietSources } from '../sources'
import type { Nav, NavProject } from '../useNav'

const row = 'flex h-[32px] items-center gap-2.5 rounded-md px-2 text-[13px] hover:bg-accent hover:no-underline'
const on = 'bg-accent font-medium text-accent-foreground'
const heading = 'px-2 pb-1 font-mono text-[10px] font-medium uppercase tracking-widest text-muted-foreground'

function Count({ n, you, word }: { n: number | null; you?: boolean; word?: string }) {
  if (n === null) return null
  const pill = Boolean(you && n > 0)
  return (
    <span className={cn('ml-auto text-xs tabular-nums text-muted-foreground', pill && 'rounded-full bg-you px-1.5 font-semibold text-background')}>
      {word ? `${n} ${word}` : n}
    </span>
  )
}

// The projects, one row each with its open epics' count. A project opens its status page; its epics are one tap
// further, behind the project bar's Epics button (navigation D2, issue #41). Projects no longer expand into epics.
export function Tree({ projects, route }: { projects: NavProject[]; route: Route }) {
  const inProject = route.screen === 'status' || route.screen === 'not-live' || (route.screen === 'board' && Boolean(route.project))
  return (
    <ul>
      {projects.map((p) => {
        const current = inProject && route.project === p.key
        return (
          <li key={p.key}>
            <a href={navHref({ screen: 'status', project: p.key })} className={cn(row, current && on)}
              aria-current={current ? 'page' : undefined}>
              <span className="flex size-4 shrink-0 items-center justify-center rounded text-[10px] font-bold text-white"
                style={{ background: projectBadgeColor(p.key) }} aria-hidden="true">{p.name[0]}</span>
              <span className="min-w-0 truncate">{p.name}</span>{' '}
              <Count n={p.open} />
            </a>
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

export function ThemeToggle() {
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
  // Called when a link inside is followed.
  onNavigate?: () => void
}

export default function Sidebar({ nav, route, onNavigate }: Props) {
  const plugins = usePlugins()
  const link = (screen: Route['screen'], href: string, label: string, Icon: typeof Inbox, n: number | null, current: boolean,
    click?: (e: MouseEvent) => void) => (
    <a href={href} className={cn(row, current && on)} aria-current={current ? 'page' : undefined} onClick={click}>
      <Icon className="size-4 text-muted-foreground" aria-hidden="true" />
      <span>{label}</span>{' '}
      <Count n={n} you={screen === 'inbox'} word={screen === 'sources' ? 'quiet' : undefined} />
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
        {link('not-live', navHref({ screen: 'not-live' }), 'Not live yet', Package, nav.notLive ?? null, route.screen === 'not-live' && !route.project)}
        {anyReported(nav.sources) && link('sources', navHref({ screen: 'sources' }), 'Sources', Plug, quietSources(nav.sources).length || null, route.screen === 'sources')}
        {link('gaps', navHref({ screen: 'gaps' }), 'For agents', Bot, null, route.screen === 'gaps')}
      </nav>
      {plugins.length > 0 && (
        <nav aria-label="Plugins">
          <h2 className={heading}>Plugins</h2>
          {plugins.map((p) => <Fragment key={p.id}>{link('plugin', navHref({ screen: 'plugin', key: p.id }), p.name, p.icon, null,
            route.screen === 'plugin' && route.key === p.id)}</Fragment>)}
        </nav>
      )}
      <nav aria-label="Projects" className="min-h-0 flex-1 overflow-y-auto">
        <h2 className={heading}>Projects</h2>
        {nav.projects && <Tree projects={nav.projects} route={route} />}
      </nav>
      <ThemeToggle />
    </div>
  )
}
