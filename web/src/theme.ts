export type Theme = 'system' | 'light' | 'dark'

const KEY = 'loopboard.theme'
const QUERY = '(prefers-color-scheme: dark)'

export function getTheme(): Theme {
  const v = localStorage.getItem(KEY)
  return v === 'light' || v === 'dark' ? v : 'system'
}

const media = () => (typeof window.matchMedia === 'function' ? window.matchMedia(QUERY) : null)

// The browser bar and the installed app's status bar: index.html has one tag per OS scheme.
const BAR = { light: '#ffffff', dark: '#09090b' }

function paintBar(t: Theme): void {
  document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]').forEach((m) => {
    const own = m.media.includes('dark') ? BAR.dark : BAR.light
    m.content = t === 'system' ? own : BAR[t]
  })
}

function apply(t: Theme): void {
  const dark = t === 'dark' || (t === 'system' && !!media()?.matches)
  document.documentElement.classList.toggle('dark', dark)
  paintBar(t)
}

export function setTheme(t: Theme): void {
  if (t === 'system') localStorage.removeItem(KEY)
  else localStorage.setItem(KEY, t)
  apply(t)
}

let listening = false

// Apply the stored choice; while it is `system`, follow the OS setting as it changes.
export function initTheme(): void {
  apply(getTheme())
  const m = media()
  if (!m || listening) return
  listening = true
  m.addEventListener?.('change', () => {
    if (getTheme() === 'system') apply('system')
  })
}
