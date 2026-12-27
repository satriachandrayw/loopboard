// Pictures of the local board, signed in as the owner:
//   node .claude/skills/verify/shot.mjs <out dir> [--phone] [--full] '#/board' '#/task/DEMO-14' ...
// Each screen at 390, 1133x744 and 1440 wide (--phone: 390 only), light and dark; --full takes the whole page's height.
// Exits 1 when a screen could not be read: an API call failed, or the page threw an error.
import { mkdirSync, readFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { join } from 'node:path'

const state = join(import.meta.dirname, '../../../worker/.wrangler/verify')
const { chromium } = createRequire(join(state, 'pw/'))('playwright')
const [out, ...rest] = process.argv.slice(2)
const hashes = rest.filter((a) => a.startsWith('#'))
if (!out || !hashes.length) throw new Error("usage: shot.mjs <out dir> [--phone] [--full] '#/board' ...")
const base = 'http://localhost:8810'
const touch = { isMobile: true, hasTouch: true, deviceScaleFactor: 2 }
const sizes = [
  { viewport: { width: 390, height: 844 }, ...touch },
  { viewport: { width: 1133, height: 744 }, ...touch },
  { viewport: { width: 1440, height: 900 } },
].slice(0, rest.includes('--phone') ? 1 : 3)

mkdirSync(out, { recursive: true })
const jwt = readFileSync(join(state, 'access/owner.jwt'), 'utf8')
const browser = await chromium.launch()
let bad = 0
for (const size of sizes) {
  for (const colorScheme of ['light', 'dark']) {
    const context = await browser.newContext({ ...size, colorScheme })
    await context.addCookies([{ name: 'CF_Authorization', value: jwt, url: base }])
    await Promise.all(hashes.map(async (hash) => {
      const page = await context.newPage()
      const errors = []
      let calls = 0
      page.on('response', (r) => {
        if (!r.url().includes('/api/')) return
        calls++
        if (r.status() >= 400) errors.push(`${r.status()} ${r.url()}`)
      })
      page.on('pageerror', (e) => errors.push(e.message))
      await page.goto(`${base}/${hash}`, { waitUntil: 'networkidle' }).catch((e) => errors.push(e.message.split('\n')[0]))
      if (!calls) errors.push('the page made no API call')
      const file = join(out, `${hash.replace(/[^\w-]+/g, '-').replace(/^-/, '')}-${size.viewport.width}-${colorScheme}.png`)
      await page.screenshot({ path: file, fullPage: rest.includes('--full') })
      console.log(errors.length ? `BAD  ${file}: ${errors.join('; ')}` : `ok   ${file}`)
      bad += errors.length
      await page.close()
    }))
    await context.close()
  }
}
await browser.close()
process.exit(bad ? 1 : 0)
