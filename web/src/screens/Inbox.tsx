import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { withSort } from '../inboxLinks'
import { navHref } from '../nav'
import type { InboxTab } from '../nav'
import { useRoute } from '../project'
import type { Nav } from '../useNav'
import NeedsYou from './NeedsYou'
import Unfiled from './Unfiled'

// Everything waiting on the owner: answers to give (Needs you) and items to file (Unfiled). What agents have to fill in
// is on a page of its own (Gaps.tsx, loopboard#107).
export default function Inbox({ nav }: { nav: Nav }) {
  const route = useRoute()
  const go = (tab: string) => {
    // The project and the Needs you sort stay across tabs (#38), so coming back finds the list as he left it.
    window.location.hash = withSort(navHref({ screen: 'inbox', tab: tab as InboxTab, project: route.project }), window.location.hash)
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
      {route.tab === 'unfiled' ? <Unfiled embedded /> : <NeedsYou embedded selected={route.sel} />}
    </main>
  )
}
