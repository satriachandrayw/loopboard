// Hash routes and the filters kept in them.
import { pluginById } from './plugins'

// `projects`: the project picker, before any project was opened on the device (navigation D2, issue #41).
export type Screen = 'inbox' | 'board' | 'stalled' | 'epic' | 'task' | 'status' | 'projects' | 'sources' | 'gaps' | 'not-live' | 'plugin'
export type InboxTab = 'needs' | 'unfiled'
// The lists for agents (loopboard#107), a page of their own: nothing on them waits for the owner.
export type GapsTab = 'evidence' | 'format'
const TABS: Partial<Record<Screen, (InboxTab | GapsTab)[]>> = { inbox: ['needs', 'unfiled'], gaps: ['evidence', 'format'] }

export interface Route {
  screen: Screen
  key: string | null // epic or task key for #/epic/<KEY>[/<words>] and #/task/<KEY>[/<words>], a plugin's id for #/plugin/<id>
  project: string // '' = all projects; the project of #/status?project=<KEY>
  epic: string // '' unless screen is 'board'
  tab: InboxTab | GapsTab
  sel: string | null
}

const BOARD = '#/board'

// Query values, decoded; null when any escape is malformed.
function parseQuery(q: string): Record<string, string> | null {
  const out: Record<string, string> = {}
  try {
    for (const part of q.split('&')) {
      if (!part) continue
      const i = part.indexOf('=')
      const k = decodeURIComponent(i < 0 ? part : part.slice(0, i))
      if (!(k in out)) out[k] = i < 0 ? '' : decodeURIComponent(part.slice(i + 1))
    }
  } catch {
    return null
  }
  return out
}

interface Split {
  path: string[]
  query: Record<string, string>
}

// `#/a/b?x=1` -> { path: ['a','b'], query: {x:'1'} }; null on a malformed escape.
// What follows the second part (`#/task/<KEY>/<words of the title>`) is for people and is never read.
function split(hash: string): Split | null {
  const h = hash.startsWith('#') ? hash.slice(1) : hash
  const qi = h.indexOf('?')
  const query = parseQuery(qi < 0 ? '' : h.slice(qi + 1))
  if (query === null) return null
  const path = (qi < 0 ? h : h.slice(0, qi)).split('/').filter((s) => s !== '').slice(0, 2)
  try {
    return { path: path.map((s) => decodeURIComponent(s)), query }
  } catch {
    return null
  }
}

const SCREENS: Screen[] = ['inbox', 'board', 'stalled', 'epic', 'task', 'status', 'projects', 'sources', 'gaps', 'not-live', 'plugin']

const FALLBACK: Route = { screen: 'board', key: null, project: '', epic: '', tab: 'needs', sel: null }

export function parseRoute(hash: string, stored: string): Route {
  const s = split(hash)
  if (!s) return { ...FALLBACK, project: stored }
  const name = s.path[0] as Screen | undefined
  const screen: Screen = name && SCREENS.includes(name) ? name : 'board'
  const key = (screen === 'epic' || screen === 'task') && s.path[1] ? s.path[1] : null
  if ((screen === 'epic' || screen === 'task') && !key) return { ...FALLBACK, project: stored }
  if (screen === 'plugin') return pluginById(s.path[1]) ? { ...FALLBACK, screen, key: s.path[1] } : { ...FALLBACK, project: stored }
  const q = s.query
  // A project's status page needs a project: the URL's, else the last one picked, else the board.
  if (screen === 'status' && !(q.project || stored)) return { ...FALLBACK, project: stored }
  const project = screen === 'epic' || screen === 'task' ? '' : q.project || (screen === 'board' || screen === 'status' ? stored : '')
  return {
    screen,
    key,
    project,
    epic: screen === 'board' ? (q.epic ?? '') : '',
    tab: TABS[screen]?.find((t) => t === q.tab) ?? TABS[screen]?.[0] ?? 'needs',
    sel: screen === 'inbox' ? q.sel || null : null,
  }
}

export function navHref(r: Partial<Route> & { screen: Screen }): string {
  const enc = encodeURIComponent
  if (r.screen === 'epic' || r.screen === 'task' || r.screen === 'plugin') return r.key ? `#/${r.screen}/${enc(r.key)}` : BOARD
  const params: Record<string, string | null | undefined> =
    r.screen === 'board' ? { project: r.project, epic: r.epic }
    : r.screen === 'projects' || r.screen === 'sources' ? {}
    : r.screen === 'stalled' || r.screen === 'status' || r.screen === 'not-live' ? { project: r.project }
    : r.screen === 'gaps' ? { project: r.project, tab: r.tab }
    : { project: r.project, tab: r.tab, sel: r.sel }
  const qs = Object.entries(params).filter(([, v]) => v).map(([k, v]) => `${k}=${enc(v as string)}`).join('&')
  return `#/${r.screen}${qs ? `?${qs}` : ''}`
}

// The canonical hash to replace the current one with, or null when it is already canonical.
export function redirectFor(hash: string): string | null {
  const s = split(hash)
  if (!s) return BOARD
  const [head, arg] = s.path
  if (head === 'needs-you') return navHref({ screen: 'inbox', tab: 'needs', sel: arg })
  if (head === 'unfiled') return navHref({ screen: 'inbox', tab: 'unfiled' })
  if (head === 'tasks') return navHref({ screen: 'board', project: s.query.project, epic: s.query.epic })
  if (head === 'epic' || head === 'task') return arg ? null : BOARD
  if (head === 'plugin') return pluginById(arg) ? null : BOARD
  if (head === 'inbox' && (s.query.tab === 'evidence' || s.query.tab === 'format')) { // where they were until loopboard#107
    return navHref({ screen: 'gaps', tab: s.query.tab, project: s.query.project })
  }
  if (head === 'gaps' || head === 'inbox' || head === 'board' || head === 'stalled' || head === 'status' || head === 'projects' || head === 'sources' || head === 'not-live') return null
  return BOARD
}
