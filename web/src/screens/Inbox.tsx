import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { withSort } from '../inboxLinks'
import { navHref } from '../nav'
import type { InboxTab } from '../nav'
import { useRoute } from '../project'
import type { Nav } from '../useNav'
import Evidence from './Evidence'
import Format from './Format'
import NeedsYou from './NeedsYou'
import Unfiled from './Unfiled'

// Everything waiting on the owner: answers to give (Needs you), items to file (Unfiled) and open tasks
// missing their evidence (Evidence), and open work missing part of the filing template (Format). The Evidence
// and Format counts are their own: they are not in the Inbox count.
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
            <TabsTrigger value="evidence">Evidence{count(nav.evidence)}</TabsTrigger>
            <TabsTrigger value="format">Format{count(nav.format)}</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>
      {route.tab === 'needs' ? <NeedsYou embedded selected={route.sel} />
        : route.tab === 'evidence' ? <Evidence embedded />
        : route.tab === 'format' ? <Format embedded /> : <Unfiled embedded />}
    </main>
  )
}
