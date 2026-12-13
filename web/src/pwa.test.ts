import { afterEach, describe, expect, it, vi } from 'vitest'
import html from '../index.html?raw'
import manifestText from '../public/manifest.webmanifest?raw'
import css from './index.css?raw'
import { setTheme } from './theme'

// Every PNG in web/public as a data URL, so a test can check the file exists and read its size.
const pngs = import.meta.glob('../public/*.png', { query: '?inline', import: 'default', eager: true }) as Record<string, string>

function pngSize(name: string): [number, number] | null {
  const url = pngs[`../public/${name}`]
  if (!url) return null
  const bytes = Uint8Array.from(atob(url.slice(url.indexOf(',') + 1)), (c) => c.charCodeAt(0))
  const view = new DataView(bytes.buffer)
  return [view.getUint32(16), view.getUint32(20)] // IHDR width and height
}

function head(): Document {
  return new DOMParser().parseFromString(html, 'text/html')
}

const meta = (doc: Document, name: string) => doc.querySelector(`meta[name="${name}"]`)?.getAttribute('content')

// The block of a top-level at-rule, braces balanced, so a test reads only the rules inside it.
function block(source: string, start: string): string {
  const i = source.indexOf(start)
  if (i < 0) return ''
  let depth = 0
  for (let j = source.indexOf('{', i); j < source.length; j++) {
    if (source[j] === '{') depth++
    else if (source[j] === '}' && --depth === 0) return source.slice(i, j + 1)
  }
  return ''
}

describe('native-app viewport', () => {
  it('the viewport turns off pinch zoom and keeps the notch cover', () => {
    const parts = (meta(head(), 'viewport') ?? '').split(',').map((p) => p.trim())
    expect(parts).toEqual(expect.arrayContaining([
      'width=device-width', 'initial-scale=1', 'maximum-scale=1', 'user-scalable=no', 'viewport-fit=cover',
    ]))
  })

  it('the app shell stops double-tap zoom', () => {
    expect(css).toMatch(/html, body, \.app \{[^}]*touch-action: manipulation;/)
  })

  it('form fields are 16 px on touch and narrow screens, so iOS does not zoom on focus', () => {
    const touch = block(css, '@media (pointer: coarse), (hover: none), (max-width: 767px) {')
    expect(touch).toContain('input, select, textarea { font-size: 16px !important; }')
  })

  it('the desktop keeps its smaller field text outside that query', () => {
    expect(css).toContain('.field input, .field select, .field textarea {')
    expect(css).toMatch(/\.field input, \.field select, \.field textarea \{[^}]*font-size: 13px;/)
  })
})

describe('home-screen app', () => {
  it('links the manifest with credentials, because the site sits behind Cloudflare Access', () => {
    const link = head().querySelector('link[rel="manifest"]')
    expect(link?.getAttribute('href')).toBe('/manifest.webmanifest')
    expect(link?.getAttribute('crossorigin')).toBe('use-credentials')
  })

  it('has the iOS home-screen tags and the touch icon', () => {
    const doc = head()
    expect(meta(doc, 'apple-mobile-web-app-capable')).toBe('yes')
    expect(meta(doc, 'mobile-web-app-capable')).toBe('yes')
    expect(meta(doc, 'apple-mobile-web-app-status-bar-style')).toBe('default')
    expect(meta(doc, 'apple-mobile-web-app-title')).toBe('Loopboard')
    expect(doc.querySelector('link[rel="apple-touch-icon"]')?.getAttribute('href')).toBe('/apple-touch-icon.png')
    expect(pngSize('apple-touch-icon.png')).toEqual([180, 180])
  })

  it('sets a light and a dark theme colour for the browser bar', () => {
    const tags = [...head().querySelectorAll('meta[name="theme-color"]')]
    const by = Object.fromEntries(tags.map((t) => [t.getAttribute('media'), t.getAttribute('content')]))
    expect(by).toEqual({ '(prefers-color-scheme: light)': '#ffffff', '(prefers-color-scheme: dark)': '#09090b' })
  })

  it('the manifest opens full screen at the board, with icons that exist at their stated sizes', () => {
    const m = JSON.parse(manifestText)
    expect(m).toMatchObject({
      name: 'Loopboard', short_name: 'Loopboard', start_url: '/', scope: '/', display: 'standalone',
      theme_color: '#ffffff', background_color: '#ffffff',
    })
    const icons = m.icons as { src: string; sizes: string; type: string; purpose?: string }[]
    for (const icon of icons) {
      expect(icon.type).toBe('image/png')
      const [w, h] = icon.sizes.split('x').map(Number)
      expect(pngSize(icon.src.replace(/^\//, ''))).toEqual([w, h])
    }
    const has = (size: string, purpose: string) => icons.some((i) => i.sizes === size && (i.purpose ?? 'any') === purpose)
    expect(has('192x192', 'any')).toBe(true)
    expect(has('512x512', 'any')).toBe(true)
    expect(has('512x512', 'maskable')).toBe(true)
  })

  it('in the installed app the page clears the home indicator when there is no bottom bar', () => {
    const standalone = block(css, '@media (display-mode: standalone) {')
    expect(standalone).toContain('.app:not(.with-bottom-nav) { padding-bottom: env(safe-area-inset-bottom); }')
    expect(css).toMatch(/\.bottom-nav \{[^}]*padding-bottom: env\(safe-area-inset-bottom\);/)
    expect(css).toMatch(/\.app \{[^}]*padding-top: env\(safe-area-inset-top\);/)
  })
})

describe('theme colour follows the theme picker', () => {
  afterEach(() => {
    document.head.querySelectorAll('meta[name="theme-color"]').forEach((m) => m.remove())
    localStorage.clear()
    vi.unstubAllGlobals()
  })

  function addMetas() {
    for (const [scheme, colour] of [['light', '#ffffff'], ['dark', '#09090b']]) {
      const m = document.createElement('meta')
      m.name = 'theme-color'
      m.media = `(prefers-color-scheme: ${scheme})`
      m.content = colour
      document.head.append(m)
    }
    return [...document.head.querySelectorAll('meta[name="theme-color"]')].map((m) => m as HTMLMetaElement)
  }

  it('a picked theme paints the browser bar in that theme whatever the OS says', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {} }))
    const metas = addMetas()
    setTheme('dark')
    expect(metas.map((m) => m.content)).toEqual(['#09090b', '#09090b'])
    setTheme('light')
    expect(metas.map((m) => m.content)).toEqual(['#ffffff', '#ffffff'])
  })

  it('back on system, each tag returns to the colour of its own scheme', () => {
    vi.stubGlobal('matchMedia', () => ({ matches: true, addEventListener() {} }))
    const metas = addMetas()
    setTheme('light')
    setTheme('system')
    expect(metas.map((m) => m.content)).toEqual(['#ffffff', '#09090b'])
  })
})
