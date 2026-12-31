// Where a detail page's Back control goes.
//
// Each new history entry is stamped (in history.state) with the hash it was opened from. A page opened from a
// screen in the app goes back through the history, so the URL-kept filters and tab return and the browser Back
// button agrees with it. A page opened from a link (no stamp, or a null one) goes up to its parent instead, and an
// "up" move stamps the parent as opened directly, so pressing Back again climbs on rather than looping back.
import { parseRoute, redirectFor } from './nav'
import { pluginById } from './plugins'
import { getProject } from './project'

const FROM = 'loopboardFrom'
let goingUp = false

type Stamped = Record<string, unknown> & { [FROM]: string | null }
const isStamped = (s: unknown): s is Stamped => !!s && typeof s === 'object' && FROM in s

function stamp(from: string | null): void {
  const s: unknown = history.state
  history.replaceState({ ...(s && typeof s === 'object' ? s : {}), [FROM]: from }, '')
}

const hashOf = (url: string) => (url.includes('#') ? url.slice(url.indexOf('#')) : '')

// A revisited entry (browser Back/Forward, or our own Back) keeps the stamp it got when it was first opened.
function onHashChange(e: HashChangeEvent): void {
  const up = goingUp
  goingUp = false
  if (isStamped(history.state)) return
  stamp(up ? null : hashOf(e.oldURL))
}

// Marks the current entry as opened directly (from a link, a bookmark or a new tab). The app does this for the
// entry it loads on, so a later browser Back to it is not read as a new entry opened from the page left.
export function markOpenedDirectly(): void {
  stamp(null)
}

if (typeof window !== 'undefined') {
  if (!isStamped(history.state)) markOpenedDirectly()
  window.addEventListener('hashchange', onHashChange)
}

// The hash this page was opened from inside the app, or null when it was opened from a link.
export function cameFrom(): string | null {
  const s: unknown = history.state
  return isStamped(s) && typeof s[FROM] === 'string' ? s[FROM] : null
}

// Open the parent page as an "up" move.
export function goUp(hash: string): void {
  goingUp = true
  window.location.hash = hash
}

// The name of the screen a hash shows, as the Back control words it.
export function screenName(hash: string): string {
  const r = parseRoute(redirectFor(hash) ?? hash, getProject())
  if (r.screen === 'inbox') return 'Inbox'
  if (r.screen === 'gaps') return 'For agents'
  if (r.screen === 'stalled') return 'Stalled'
  if (r.screen === 'not-live') return 'Not live yet'
  if (r.screen === 'plugin') return pluginById(r.key)?.name ?? 'All work'
  if ((r.screen === 'epic' || r.screen === 'task') && r.key) return r.key
  if (r.epic) return `${r.epic} tasks`
  return r.project ? `${r.project} board` : 'All work'
}
