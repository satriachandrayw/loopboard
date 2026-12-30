// The Sandboxes page (docs/plugins.md), on the example the Worker's own tests send.
import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import EXAMPLE from '../../../../worker/tests/data/plugin_sandboxes.json'
import { stubApi } from '../../test/api'
import { clearToken } from '../../token'
import Page from './Page'

const MADE = Date.parse(EXAMPLE.made_at) / 1000
type Any = any // eslint-disable-line -- the tests bend the report in ways its type forbids
const TASKS = [{ source: 'orca', id: 'builder#901', key: 'SHOP-901' }, { source: 'paperclip', id: 'example-1', key: 'BLOG-902' }]
const answer = (change: (r: Any) => void = () => {}, extra: object = {}) => {
  const report: Any = structuredClone(EXAMPLE)
  change(report)
  return { id: 'sandboxes', made_at: MADE, arrived_at: MADE, old_after: 900, tasks: TASKS, report, ...extra }
}
const at = (minutes: number) => vi.setSystemTime((MADE + minutes * 60) * 1000)
const show = (body: unknown = answer()) => { stubApi({ '/api/plugins/sandboxes': body }); return render(<Page />) }
const text = (e: Element | null | undefined) => (e?.textContent ?? '').replace(/\u00a0/g, ' ')
const first = () => text(document.querySelector('.sx-sum'))
const box = (name: string | RegExp) => screen.findByRole('region', { name })
const rows = (b: HTMLElement) => within(b).getAllByRole('listitem').map((li) => [...li.querySelectorAll('.sx-n, .sx-t, .sx-s > *, .sx-w > *')].map(text).join(' | '))
const cut = (...parts: string[]) => (r: Any) => { for (const x of r.read) if (parts.includes(x.part)) { x.ok = false; x.last_good_at = '2026-12-30T20:50:00+07:00' } }

beforeEach(() => { clearToken(); vi.useFakeTimers({ toFake: ['Date'] }); at(1) })
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

it('test_the_page_says_what_the_drawing_says', async () => {
  show()
  expect(rows(await box('Runs now'))).toEqual([
    'Shop: shorter report on phones | machine-a | SHOP-901 | Builder | 58 min | since 20:16',
    'Shop: checks on branch report-fonts ↗ | machine-b | Woodpecker | 19 min | since 20:55',
    'Blog: review the receipt email | machine-d | BLOG-902 | Paperclip | 12 min | since 21:02',
    'Board: checks on branch phone-list ↗ | machine-c | GitHub | 3 min | since 21:11'])
  expect(first()).toBe('4 jobs run now. 5 agent tasks and 2 CI jobs wait; the longest for 2 h 30 min.')
  expect(text(document.querySelector('.sx-upd'))).toBe('Updated 1 min ago, at 21:14')
  expect(rows(await box('Agents waiting'))).toEqual([
    '1 | Shop: payment page shows an old price | Live fix | Builder | 5 min | since 21:09',
    '2 | Library: close two review points on search | Pull request | Editor | 48 min | since 20:26',
    '3 | Library: export a book list | New work | Editor | 1 h 55 min | since 19:19',
    '4 | Command: test the new browser image | New work | Helper | 1 h 12 min | since 20:02',
    '5 | Board: try a calmer Stalled page | Draft | Writer | 2 h 30 min | since 18:44'])
  expect(rows(await box('CI jobs waiting'))).toEqual(['Shop: checks on branch new-prices ↗ | Woodpecker | 11 min | since 21:03',
    'Blog: checks on branch blog-links ↗ | Woodpecker | 4 min | since 21:10'])
  const machines = [...(await box('Machines')).querySelectorAll('li')].map((li) => [li.querySelector('.sx-t'), li.querySelector('.sx-s'), li.querySelector('.sx-w')].map(text).join(' | '))
  expect(machines).toEqual([
    'machine-a | Open to agents | 1 of 1 in use',
    "machine-b | Closed to agents. Lent to the shop's checks until they move | 1 job",
    "machine-c | Closed to agents. Runs GitHub's checks | 1 job",
    "machine-d | Closed to agents. Kept for Paperclip and GitHub's checks. 2 finished sandboxes are kept to use again | 1 job",
    "machine-e | Closed to agents. Runs Paperclip and the blog's checks | No job",
    'machine-f | Closed to agents. Not switched on for sandboxes yet | No job'])
  const waits = [...(await box('Waits today until 21:14')).querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(text).join(' | '))
  expect(waits).toEqual(['Agents | 38 min | 3 h 29 min | 14', 'CI jobs until 21:00 | 3 min | 26 min | 52'])
  expect([...document.querySelectorAll('.count')].map(text)).toEqual(['4', '5', '2'])
  expect(document.querySelector('.quiet-bar, .sx-fail')).toBeNull()
})

it('test_a_record_with_a_task_links_to_it_and_one_without_is_plain_text', async () => {
  show()
  const running = await box('Runs now')
  expect(within(running).getByRole('link', { name: 'Shop: shorter report on phones' }).getAttribute('href')).toBe('#/task/SHOP-901')
  expect(within(running).getByRole('link', { name: 'SHOP-901' }).getAttribute('href')).toBe('#/task/SHOP-901')
  const run = within(running).getByRole('link', { name: /report-fonts/ })
  expect([run.getAttribute('href'), run.getAttribute('target'), run.getAttribute('rel')]).toEqual(['https://example.test/run/2', '_blank', 'noopener noreferrer'])
  // Its record is on nobody's board.
  expect(within(await box('Agents waiting')).queryAllByRole('link')).toEqual([])
})

it('test_only_a_web_address_becomes_a_link_and_text_stays_text', async () => {
  show(answer((r) => {
    r.waiting.ci = ['javascript:alert(1)', 'data:text/html,x', '//x', 'JAVASCRIPT:x'].map((url, i) => ({ ...r.waiting.ci[0], url, title: `<img src=x> ${i}` }))
  }))
  const ci = await box('CI jobs waiting')
  expect(within(ci).queryAllByRole('link')).toEqual([])
  expect(within(ci).getByText('<img src=x> 0')).toBeTruthy()
  expect(ci.querySelector('img')).toBeNull()
})

it('test_an_old_report_shows_clock_times_and_no_running_minutes', async () => {
  at(47)
  show()
  expect(text((await screen.findByRole('status')))).toBe('No update for 47 min. This is how it was at 21:14, not how it is now. The home server that sends it may be off.')
  expect(first()).toBe('4 jobs ran. 5 agent tasks and 2 CI jobs waited.')
  expect(document.querySelector('.sx-upd')).toBeNull()
  expect(rows(await box('Ran at 21:14'))[0]).toBe('Shop: shorter report on phones | machine-a | SHOP-901 | Builder | since 20:16')
  for (const name of ['Ran at 21:14', 'Agents waiting at 21:14', 'CI jobs waiting at 21:14', 'Machines at 21:14']) {
    expect(text(await box(name)), name).not.toMatch(/\d (min|h|days)\b/)
  }
})

it('test_it_turns_old_at_the_limit_the_server_gives', async () => {
  at(14.9)
  const r = show()
  await box('Runs now')
  r.unmount()
  at(15)
  show()
  await box('Ran at 21:14')
})

it('test_yesterdays_report_says_which_day', async () => {
  at(24 * 60)
  show()
  expect(text(await screen.findByRole('status'))).toContain('No update for 24 h 00 min. This is how it was at 30 Dec 21:14')
  await box('Waits on 30 Dec until 21:14')
})

it('test_ci_that_could_not_be_read_is_named_and_its_old_entries_are_not_shown', async () => {
  show(answer(cut('ci')))
  const running = await box('Runs now')
  expect(first()).toBe("2 jobs run now. 5 agent tasks wait; the longest for 2 h 30 min. CI can't be read, so its jobs are missing here.")
  expect(rows(running)).toHaveLength(2)
  expect(text(running)).toContain('Running CI jobs are not shown: CI could not be read since 20:50.')
  const ci = await box('CI jobs waiting')
  expect(text(ci)).toBe('CI jobs waitingThe CI list could not be read since 20:50. Jobs may wait that are not shown.')
  expect([...document.querySelectorAll('.count')].map(text)).toEqual(['5'])
  expect([...(await box('Machines')).querySelectorAll('.sx-w')].map(text)).toEqual(['1 of 1 in use', 'Not known', 'Not known', 'At least 1 job', 'Not known', 'No job'])
})

it('test_the_same_holds_for_agents_and_paperclip', async () => {
  show(answer((r) => { cut('agents')(r); r.waiting.ci = [] }))
  const agents = await box('Agents waiting')
  expect(text(agents)).toBe("Agents waitingThe agents' list could not be read since 20:50. Tasks may wait that are not shown.")
  expect(first()).toBe("3 jobs run now. No CI job waits. The agent sandboxes can't be read, so their jobs are missing here.")
  // An open machine nobody could look at is not free.
  expect(text((await box('Machines')).querySelector('.sx-w'))).toBe('Not known')
  cleanup()
  show(answer(cut('paperclip')))
  expect(text(await box('Runs now'))).toContain('Running Paperclip jobs are not shown: Paperclip could not be read since 20:50.')
  // Neither the job nor the two finished sandboxes from before it failed.
  expect(text(await box('Machines'))).not.toContain('finished')
  expect(first()).toContain("Paperclip can't be read, so its jobs are missing here.")
})

it('test_nothing_waits_is_never_said_while_a_part_is_missing', async () => {
  for (const parts of [['agents'], ['ci'], ['paperclip'], ['agents', 'ci'], ['agents', 'ci', 'paperclip']]) {
    const r = show(answer((x) => { cut(...parts)(x); x.running = []; x.waiting = { agents: [], ci: [] } }))
    const running = await box('Runs now')
    expect(first(), parts.join()).not.toMatch(/Nothing waits|No job|^\d/)
    expect(first()).toMatch(/can't be read, so (its|their) jobs are missing here\.$/)
    expect(within(running).queryByText('No job runs.')).toBeNull()
    r.unmount()
  }
  expect(first()).toBe('')
})

it('test_a_part_that_was_never_read_says_so', async () => {
  show(answer((r) => { r.read = [{ part: 'agents', ok: false }]; r.running = []; r.waiting = { agents: [], ci: [] }; r.today = {} }))
  expect(text(await box('Agents waiting'))).toContain("The agents' list has not been read yet. Tasks may wait that are not shown.")
  expect(text(await box('CI jobs waiting'))).toContain('The CI list has not been read yet.')
  expect(first()).toBe('The agent sandboxes, CI and Paperclip have not been read yet, so their jobs are missing here.')
  expect(text(await box(/^Waits today/))).toContain('Not counted yet.')
})

it('test_a_free_machine_and_nothing_waiting', async () => {
  show(answer((r) => { r.running = r.running.filter((x: Any) => x.machine !== 'machine-a'); r.waiting = { agents: [], ci: [] } }))
  await box('Runs now')
  expect(first()).toBe('3 jobs run now. Nothing waits. machine-a is free for agents.')
  expect(text((await box('Machines')).querySelector('.sx-w'))).toBe('Free')
  expect(text(await box('Agents waiting'))).toBe('Agents waiting 0No agent waits.')
  expect(text(await box('CI jobs waiting'))).toBe('CI jobs waiting 0No CI job waits.')
})

it('test_what_the_script_may_leave_out', async () => {
  show(answer((r) => {
    r.today = { agents: { made_at: EXAMPLE.made_at, started: 0 } }
    r.running = [{ part: 'agents', machine: 'machine-a', state: 'working', since: r.made_at }]
    r.waiting = { agents: [r.waiting.agents[0]], ci: [] }
  }))
  expect(rows(await box('Runs now'))).toEqual(['No title | machine-a | 0 min | since 21:14'])
  expect(first()).toBe('1 job runs now. 1 agent task waits, for 5 min.')
  const waits = await box(/^Waits today/)
  expect([...waits.querySelectorAll('tbody tr')].map((tr) => [...tr.children].map(text).join(' | '))).toEqual(['Agents | – | – | 0'])
})

it('test_before_the_first_report', async () => {
  show({ id: 'sandboxes', report: null })
  await screen.findByText(/^No report has arrived yet/)
  expect(screen.queryByRole('region')).toBeNull()
})

it('test_it_keeps_itself_fresh_and_turns_old_when_nothing_can_be_read', async () => {
  vi.useFakeTimers({ toFake: ['Date', 'setInterval', 'clearInterval'] })
  at(1)
  let body: unknown = answer()
  stubApi({ '/api/plugins/sandboxes': () => body })
  render(<Page />)
  await box('Runs now')
  body = answer((r) => { r.running = [] }, { made_at: MADE + 120 })
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
  await waitFor(() => expect(first()).toMatch(/^No job runs now/))
  body = new Response('no', { status: 500 })
  await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
  await screen.findByText('The newest report could not be loaded. Trying again.')
  await act(async () => { await vi.advanceTimersByTimeAsync(17 * 60_000) })
  expect(text(await screen.findByRole('status'))).toContain('No update for')
  expect(text(screen.getByRole('status'))).toContain('Trying again.')
  await box(/^Ran at/)
})
