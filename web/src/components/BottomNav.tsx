import { Clock, FolderKanban, Inbox, LayoutGrid } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { navHref } from '../nav'
import type { Route } from '../nav'
import { setProject } from '../project'
import { CHOOSE_PROJECT_EVENT, useLastProject } from '../projectNav'
import type { Nav } from '../useNav'

const tab = 'flex h-[56px] w-full flex-col items-center justify-center gap-1 text-[11px] text-muted-foreground hover:no-underline'
const tabOn = 'font-medium text-foreground'

// The icon with its count badge; amber only for a non-zero Inbox (work waiting on you).
function TabFace({ Icon, label, n, you, current }: { Icon: LucideIcon; label: string; n?: number | null; you?: boolean; current: boolean }) {
  const badge = n !== null && n !== undefined && n > 0
  return (
    <>
      <span className={cn('relative flex h-[28px] w-[56px] items-center justify-center rounded-full', current && 'bg-accent')}>
        <Icon className="size-5" aria-hidden="true" />
        {badge && (
          <span className={cn('absolute top-0 left-[32px] min-w-[18px] rounded-full px-1 text-center text-[10px] leading-[16px] font-semibold tabular-nums',
            you ? 'bg-you text-background' : 'bg-muted text-foreground ring-1 ring-border')}>
            {n}
          </span>
        )}
      </span>
      <span>{label}</span>
    </>
  )
}

function TabLink({ href, Icon, label, n, you, current, onClick }: {
  href: string; Icon: LucideIcon; label: string; n?: number | null; you?: boolean; current: boolean; onClick?: () => void
}): ReactNode {
  return (
    <a href={href} className={cn(tab, current && tabOn)} aria-current={current ? 'page' : undefined}
      aria-label={n === null || n === undefined ? label : `${label} ${n}`} onClick={onClick}>
      <TabFace Icon={Icon} label={label} n={n} you={you} current={current} />
    </a>
  )
}

// Phone and tablet navigation: Inbox, All work, Stalled, and Projects, which opens the last project's status
// (navigation D2, issue #41); the project bar on that screen picks another project and opens its epics. Before any
// project was opened on the device, Projects opens the project picker instead of a project chosen for him.
export default function BottomNav({ nav, route }: { nav: Nav; route: Route }) {
  const last = useLastProject()
  // A plugin's page opens from All work here, so it stays under that tab.
  const allWork = (route.screen === 'board' && !route.project && !route.epic) || route.screen === 'plugin'
    || (route.screen === 'not-live' && !route.project)
  const inProject = (route.screen === 'board' && Boolean(route.project || route.epic)) || route.screen === 'epic'
    || route.screen === 'status' || route.screen === 'projects' || (route.screen === 'not-live' && Boolean(route.project))
  return (
    <nav aria-label="Bottom navigation" className="bottom-nav border-t border-border bg-card">
      <ul className="mx-auto flex max-w-[560px]">
        <li className="flex-1">
          <TabLink href={navHref({ screen: 'inbox' })} Icon={Inbox} label="Inbox" n={nav.inbox} you current={route.screen === 'inbox'} />
        </li>
        <li className="flex-1">
          <TabLink href={navHref({ screen: 'board' })} Icon={LayoutGrid} label="All work" current={allWork} onClick={() => setProject('')} />
        </li>
        <li className="flex-1">
          <TabLink href={navHref({ screen: 'stalled' })} Icon={Clock} label="Stalled" n={nav.stalled} current={route.screen === 'stalled'} />
        </li>
        <li className="flex-1">
          <TabLink href={last ? navHref({ screen: 'status', project: last }) : navHref({ screen: 'projects' })} Icon={FolderKanban}
            label="Projects" current={inProject}
            onClick={() => { if (!last) window.dispatchEvent(new Event(CHOOSE_PROJECT_EVENT)) }} />
        </li>
      </ul>
    </nav>
  )
}
