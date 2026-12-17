import { useState } from 'react'
import { Clock, FolderKanban, Inbox, LayoutGrid, X } from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@/components/ui/sheet'
import { cn } from '@/lib/utils'
import { navHref } from '../nav'
import type { Route } from '../nav'
import { setProject } from '../project'
import type { Nav } from '../useNav'
import { ThemeToggle, Tree } from './Sidebar'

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

// Phone and tablet navigation: Inbox, All work, Stalled, and a Projects sheet with the project tree and the theme.
export default function BottomNav({ nav, route }: { nav: Nav; route: Route }) {
  const [open, setOpen] = useState(false)
  const allWork = route.screen === 'board' && !route.project && !route.epic
  const inProject = (route.screen === 'board' && Boolean(route.project || route.epic)) || route.screen === 'epic'
    || route.screen === 'status'
  return (
    <>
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
            <button type="button" className={cn(tab, inProject && tabOn)} aria-haspopup="dialog" aria-expanded={open}
              data-current={inProject ? 'true' : undefined} onClick={() => setOpen(true)}>
              <TabFace Icon={FolderKanban} label="Projects" current={inProject} />
            </button>
          </li>
        </ul>
      </nav>
      <Sheet open={open} onOpenChange={setOpen}>
        <SheetContent side="bottom" aria-describedby={undefined}
          className="mx-auto max-h-[80dvh] max-w-[560px] gap-0 rounded-t-xl border-border bg-card p-0 pb-[env(safe-area-inset-bottom)]">
          <div className="flex items-center justify-between border-b border-border px-4 py-2">
            <SheetTitle className="font-mono text-[11px] font-medium uppercase tracking-widest text-muted-foreground">Projects</SheetTitle>
            <SheetClose asChild>
              <button type="button" aria-label="Close"
                className="flex size-10 items-center justify-center rounded-md text-muted-foreground hover:bg-accent">
                <X className="size-5" aria-hidden="true" />
              </button>
            </SheetClose>
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto p-3"
            onClick={(e) => { if ((e.target as HTMLElement).closest('a')) setOpen(false) }}>
            {nav.projects ? <Tree projects={nav.projects} route={route} />
              : <p className="px-2 text-sm text-muted-foreground">Loading projects…</p>}
          </div>
          <div className="border-t border-border p-3"><ThemeToggle /></div>
        </SheetContent>
      </Sheet>
    </>
  )
}
