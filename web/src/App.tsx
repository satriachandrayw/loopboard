import { useEffect } from 'react'
import type { CSSProperties } from 'react'
import BottomNav from './components/BottomNav'
import Sidebar from './components/Sidebar'
import SidebarResizer from './components/SidebarResizer'
import { redirectFor } from './nav'
import { usePageName } from './pageName'
import { projectOfKey, rememberProject } from './projectNav'
import { PluginsContext, usePluginsOn } from './plugins/on'
import PluginScreen from './plugins/PluginScreen'
import { useHash, useRoute } from './project'
import Board from './screens/Board'
import EpicDetail from './screens/EpicDetail'
import Gaps from './screens/Gaps'
import Inbox from './screens/Inbox'
import ChooseProject from './screens/ChooseProject'
import NotLive from './screens/NotLive'
import ProjectStatus from './screens/ProjectStatus'
import Sources from './screens/Sources'
import Stalled from './screens/Stalled'
import TaskDetail from './screens/TaskDetail'
import { useSidebarWidth } from './sidebarWidth'
import { SourcesContext } from './sources'
import { useBottomNav, useNarrow } from './useNarrow'
import { useNav } from './useNav'

// Old and unknown hashes are replaced by their canonical route, on load and on every change.
function useRedirects(hash: string): void {
  useEffect(() => {
    const to = redirectFor(window.location.hash)
    if (to !== null && to !== window.location.hash) window.location.replace(to)
  }, [hash])
}

export default function App() {
  const hash = useHash()
  useRedirects(hash)
  const route = useRoute()
  // The project last opened, for the Projects tab (navigation D2): any screen of a project counts.
  const opened = route.screen === 'status' || route.screen === 'board' || route.screen === 'not-live' ? route.project
    : (route.screen === 'epic' || route.screen === 'task') && route.key ? projectOfKey(route.key) : ''
  useEffect(() => { if (opened) rememberProject(opened) }, [opened])
  const narrow = useNarrow()
  const nav = useNav()
  usePageName(route, hash, nav.projects)
  const plugins = usePluginsOn()
  const sidebar = useSidebarWidth()
  const bottom = useBottomNav()
  let screen
  if (route.screen === 'inbox') screen = <Inbox nav={nav} />
  else if (route.screen === 'stalled') screen = <Stalled />
  else if (route.screen === 'not-live') screen = <NotLive key={route.project} />
  else if (route.screen === 'sources') screen = <Sources />
  else if (route.screen === 'gaps') screen = <Gaps />
  else if (route.screen === 'plugin' && route.key) screen = <PluginScreen key={route.key} id={route.key} />
  else if (route.screen === 'status' && route.project) screen = <ProjectStatus key={route.project} />
  else if (route.screen === 'projects') screen = <ChooseProject />
  else if (route.screen === 'epic' && route.key) screen = <EpicDetail key={route.key} epicKey={route.key} />
  else if (route.screen === 'task' && route.key) screen = <TaskDetail key={route.key} taskKey={route.key} />
  else screen = <Board notLive={nav.notLive} />
  return (
    <PluginsContext value={plugins}>
    <SourcesContext value={nav.sources}>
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
    </SourcesContext>
    </PluginsContext>
  )
}
