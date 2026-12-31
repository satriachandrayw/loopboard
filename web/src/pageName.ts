// What the browser tab and its history call the page (loopboard#120), and the title's words in the address.
// Titles come only from what the signed-in page has read: signed out, or not found, the tab has the key at most.
import { useEffect, useSyncExternalStore } from 'react'
import { screenName } from './back'
import { navHref, parseRoute } from './nav'
import type { Route } from './nav'
import { detailHref } from './readableLink'
import type { NavProject } from './useNav'

interface Named {
  screen: 'task' | 'epic' | 'board' // 'board': an epic's board
  opened: string // the key in the address, which stays there also when the task has another key now
  key: string
  title: string
}

let named: Named | null = null
const listeners = new Set<() => void>()
const set = (n: Named | null) => { named = n; listeners.forEach((l) => l()) }
const subscribe = (cb: () => void) => {
  listeners.add(cb)
  return () => { listeners.delete(cb) }
}

// A page says what it shows once it has read it; no title (not read, signed out, embedded): it says nothing.
export function useNamePage(screen: Named['screen'], opened: string, key: string | undefined, title: string | null | undefined): void {
  useEffect(() => {
    if (!key || !title) return
    const mine = { screen, opened, key, title }
    set(mine)
    return () => { if (named === mine) set(null) }
  }, [screen, opened, key, title])
}

const keyOf = (r: Route) => (r.screen === 'board' ? r.epic : r.key)

export function pageTitle(r: Route, n: Pick<Named, 'key' | 'title'> | null, projects: NavProject[] | null): string {
  const project = projects?.find((p) => p.key === r.project)?.name ?? r.project
  const name = n ? `${n.title}${r.screen === 'board' ? ' board' : ''} · ${n.key}`
    : r.screen === 'status' ? `${project} status`
    : r.screen === 'not-live' && r.project ? `${project}: not live yet`
    : r.screen === 'projects' ? 'Projects'
    : r.screen === 'sources' ? 'Sources'
    : r.screen === 'board' && r.epic ? `${r.epic} board`
    : r.screen === 'board' && r.project ? `${project} board`
    : screenName(navHref(r))
  return `${name} · Loopboard`
}

// Once, in App: `hash` is the address the route was read from.
export function usePageName(route: Route, hash: string, projects: NavProject[] | null): void {
  const now = useSyncExternalStore(subscribe, () => named)
  const n = now && now.screen === route.screen && now.opened === keyOf(route) ? now : null
  const title = pageTitle(route, n, projects)
  useEffect(() => { document.title = title }, [title])
  // The address gets the words too, so it can be copied from the browser. The entry keeps its state (back.ts) and its
  // key: another key would open the page anew, under what he is typing.
  const to = n && n.screen !== 'board' ? detailHref(n.screen, n.opened, n.title) : null
  useEffect(() => {
    if (!to || window.location.hash === to) return
    const [here, there] = [parseRoute(window.location.hash, ''), parseRoute(to, '')]
    if (here.screen === there.screen && here.key === there.key) window.history.replaceState(window.history.state, '', to)
  }, [to, hash])
}
