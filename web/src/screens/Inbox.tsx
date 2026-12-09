import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { navHref } from '../nav'
import { useRoute } from '../project'
import type { Nav } from '../useNav'
import NeedsYou from './NeedsYou'
import Unfiled from './Unfiled'

type Tab = 'needs' | 'unfiled'

// Everything waiting on the owner: answers to give (Needs you) and items to file (Unfiled).
export default function Inbox({ nav }: { nav: Nav }) {
  const route = useRoute()
  const go = (tab: string) => {
    window.location.hash = navHref({ screen: 'inbox', tab: tab as Tab, project: route.project })
  }
  const count = (n: number | null) => (n === null ? null : <>{' '}<span className="text-xs tabular-nums text-muted-foreground">{n}</span></>)
  return (
    <main className="screen list inbox">
      <div className="top">
        <h1 className="t">Inbox</h1>
      </div>
      <div className="filters">
        <Tabs value={route.tab} onValueChange={go}>
          <TabsList role="tablist" variant="line">
            <TabsTrigger value="needs">Needs you{count(nav.needs)}</TabsTrigger>
            <TabsTrigger value="unfiled">Unfiled{count(nav.unfiled)}</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>
      {route.tab === 'needs' ? <NeedsYou embedded selected={route.sel} /> : <Unfiled embedded />}
    </main>
  )
}
