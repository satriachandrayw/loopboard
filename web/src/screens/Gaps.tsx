import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { navHref } from '../nav'
import type { GapsTab } from '../nav'
import { useRoute } from '../project'
import Evidence from './Evidence'
import Format from './Format'

// What agents still have to fill in (loopboard#107): open tasks without their evidence, open work without a part of the
// filing template. Out of the Inbox and without a count in the menu, since nothing here waits for the owner.
export default function Gaps() {
  const route = useRoute()
  return (
    <main className="screen list gaps">
      <div className="top">
        <h1 className="t">For agents</h1>
        <p className="s">What agents still have to fill in. Nothing here waits for you.</p>
      </div>
      <div className="filters">
        <Tabs value={route.tab} onValueChange={(tab) => { window.location.hash = navHref({ screen: 'gaps', tab: tab as GapsTab, project: route.project }) }}>
          <TabsList role="tablist" variant="line">
            <TabsTrigger value="evidence">Evidence</TabsTrigger>
            <TabsTrigger value="format">Format</TabsTrigger>
          </TabsList>
        </Tabs>
      </div>
      {route.tab === 'format' ? <Format embedded /> : <Evidence embedded />}
    </main>
  )
}
