import { useEffect, useState } from 'react'
import type { CSSProperties } from 'react'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@/components/ui/sheet'
import Sidebar from './components/Sidebar'
import SidebarResizer from './components/SidebarResizer'
import { redirectFor } from './nav'
import { useHash, useRoute } from './project'
import Board from './screens/Board'
import EpicDetail from './screens/EpicDetail'
import Inbox from './screens/Inbox'
import Stalled from './screens/Stalled'
import TaskDetail from './screens/TaskDetail'
import { useSidebarWidth } from './sidebarWidth'
import { useNarrow } from './useNarrow'
import { useNav } from './useNav'

// Old and unknown hashes are replaced by their canonical route, on load and on every change.
function useRedirects(): void {
  const hash = useHash()
  useEffect(() => {
    const to = redirectFor(window.location.hash)
    if (to !== null && to !== window.location.hash) window.location.replace(to)
  }, [hash])
}

export default function App() {
  useRedirects()
  const route = useRoute()
  const narrow = useNarrow()
  const nav = useNav()
  const sidebar = useSidebarWidth()
  const [drawer, setDrawer] = useState(false)
  let screen
  if (route.screen === 'inbox') screen = <Inbox nav={nav} />
  else if (route.screen === 'stalled') screen = <Stalled />
  else if (route.screen === 'epic' && route.key) screen = <EpicDetail key={route.key} epicKey={route.key} />
  else if (route.screen === 'task' && route.key) screen = <TaskDetail key={route.key} taskKey={route.key} />
  else screen = <Board />
  return (
    <div className={`app${narrow ? ' narrow' : ''}`}>
      {narrow && (
        <header className="bar">
          <button type="button" className="menu-btn" aria-label="Open navigation" onClick={() => setDrawer(true)}>☰</button>
          <a className="logo" href="#/board">◎ loopboard</a>
        </header>
      )}
      <div className="shell" style={{ '--sidebar-w': `${sidebar.width}px` } as CSSProperties}>
        {!narrow && (
          <aside className="side shrink-0 border-r bg-card">
            <Sidebar nav={nav} route={route} />
            <SidebarResizer width={sidebar.width} onChange={sidebar.setWidth} onReset={sidebar.reset} />
          </aside>
        )}
        <div className="main-col">{screen}</div>
      </div>
      {narrow && (
        <Sheet open={drawer} onOpenChange={setDrawer}>
          <SheetContent side="left" aria-label="Navigation" aria-describedby={undefined}
            className="w-[280px] bg-card p-0">
            <SheetTitle className="sr-only">Navigation</SheetTitle>
            <SheetClose asChild>
              <button type="button" className="drawer-close" aria-label="Close navigation">×</button>
            </SheetClose>
            <Sidebar nav={nav} route={route} onNavigate={() => setDrawer(false)} />
          </SheetContent>
        </Sheet>
      )}
    </div>
  )
}
