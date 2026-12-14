import { useEffect } from 'react'
import type { CSSProperties } from 'react'
import BottomNav from './components/BottomNav'
import Sidebar from './components/Sidebar'
import SidebarResizer from './components/SidebarResizer'
import { redirectFor } from './nav'
import { useHash, useRoute } from './project'
import Board from './screens/Board'
import EpicDetail from './screens/EpicDetail'
import Inbox from './screens/Inbox'
import ProjectStatus from './screens/ProjectStatus'
import Stalled from './screens/Stalled'
import TaskDetail from './screens/TaskDetail'
import { useSidebarWidth } from './sidebarWidth'
import { useBottomNav, useNarrow } from './useNarrow'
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
  const bottom = useBottomNav()
  let screen
  if (route.screen === 'inbox') screen = <Inbox nav={nav} />
  else if (route.screen === 'stalled') screen = <Stalled />
  else if (route.screen === 'status' && route.project) screen = <ProjectStatus key={route.project} />
  else if (route.screen === 'epic' && route.key) screen = <EpicDetail key={route.key} epicKey={route.key} />
  else if (route.screen === 'task' && route.key) screen = <TaskDetail key={route.key} taskKey={route.key} />
  else screen = <Board />
  return (
    <div className={`app${narrow ? ' narrow' : ''}${bottom ? ' with-bottom-nav' : ''}`}>
      <div className="shell" style={{ '--sidebar-w': `${sidebar.width}px` } as CSSProperties}>
        {!bottom && (
          <aside className="side shrink-0 border-r bg-card">
            <Sidebar nav={nav} route={route} />
            <SidebarResizer width={sidebar.width} onChange={sidebar.setWidth} onReset={sidebar.reset} />
          </aside>
        )}
        <div className="main-col">{screen}</div>
      </div>
      {bottom && <BottomNav nav={nav} route={route} />}
    </div>
  )
}
