import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { REFRESH_EVENT } from '../format'
import { resetNoteConfig } from '../noteLinks'
import { clearToken } from '../token'
import { json, stubApi, taskView } from '../test/api'
import TaskDetail from './TaskDetail'

beforeEach(() => { clearToken(); resetNoteConfig() })
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const ME = 'owner@example.com'
const MY_DESIGN = { kind: 'note', ref: 'designs/Checkout - Design.md', title: 'Checkout - Design', role: 'design', added_by: ME, added_at: 1 }
const THEIR_RESEARCH = { kind: 'url', ref: 'https://example.com/notes', title: 'Field notes', role: 'research', added_by: 'hermes', added_at: 2 }

const READY = {
  stage: 'ready', missing: ['plan'],
  checks: [{ rule: 'design', ok: true, ref: MY_DESIGN.ref, from: 'task' }, { rule: 'plan', ok: false }],
  exempt: [{ rule: 'tracker', why: 'no_repo' }],
}
const READY_DONE = { ...READY, missing: [], checks: [READY.checks[0], { rule: 'plan', ok: true, ref: 'plans/Checkout - Plan.md', from: 'task' }] }
const RUNNING = {
  stage: 'in_progress', missing: ['agent'],
  checks: [{ rule: 'design', ok: true, ref: 'd.md', from: 'task' }, { rule: 'plan', ok: true, ref: 'p.md', from: 'task' },
    { rule: 'agent', ok: false }],
  exempt: [{ rule: 'tracker', why: 'no_repo' }],
}

function detail(extra: Record<string, unknown> = {}) {
  return {
    ...taskView(41, 'todo', { summary: 'Pin the runtime', reason: 'Moved by hand', links_summary: {} }),
    merged_into: null, done_confirmed_at: null, created_at: 1, updated_at: 1, links: [], events: [], activity: [],
    activity_total: 0, docs: [MY_DESIGN, THEIR_RESEARCH], epic_docs: [], evidence: READY, ...extra,
  }
}

const writes = (f: ReturnType<typeof stubApi>, method: string) => f.mock.calls
  .filter((c) => c[1]?.method === method).map((c) => ({ url: String(c[0]), body: JSON.parse(String(c[1]!.body)) }))
const taskGets = (f: ReturnType<typeof stubApi>) => f.mock.calls
  .filter((c) => String(c[0]).startsWith('/api/tasks/DEMO-41') && (c[1]?.method ?? 'GET') === 'GET').length
const panel = () => screen.getByRole('complementary', { name: 'Properties' })
// The Properties panel sits in the Details sheet, behind the `…` (Details) button of the top bar.
const loaded = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'Details' }))
  return screen.findByRole('complementary', { name: 'Properties' })
}

async function openForm() {
  await loaded()
  await userEvent.click(await within(panel()).findByRole('button', { name: 'Add link' }))
  return within(panel()).getByRole('form', { name: 'Add link' })
}

it('test_add_link_sends_my_links_plus_the_new_one_and_refreshes', async () => {
  let n = 0
  const f = stubApi({
    '/api/health': { principal: ME },
    'GET /api/tasks/DEMO-41': () => (n++ === 0 ? detail() : detail({ evidence: READY_DONE })),
    'PUT /api/doc-links': (_u: string, init?: RequestInit) => ({ subject: 'DEMO-41', links: JSON.parse(String(init!.body)).links }),
  })
  const changed = vi.fn()
  window.addEventListener(REFRESH_EVENT, changed)
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  // The first missing doc rule is the default role.
  expect((within(form).getByLabelText('Role') as HTMLSelectElement).value).toBe('plan')
  expect((within(form).getByLabelText('Kind') as HTMLSelectElement).value).toBe('note')
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/Checkout - Plan.md')
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  await waitFor(() => expect(writes(f, 'PUT')).toHaveLength(1))
  expect(writes(f, 'PUT')[0]).toEqual({ url: '/api/doc-links', body: { subject: 'DEMO-41', links: [
    { kind: 'note', ref: MY_DESIGN.ref, title: MY_DESIGN.title, role: 'design' },
    { kind: 'note', ref: 'plans/Checkout - Plan.md', title: 'Checkout - Plan', role: 'plan' },
  ] } })
  // The Evidence rows reload from the task, and the rest of the app (board chip, counts) is told.
  await waitFor(() => expect(taskGets(f)).toBe(2))
  await waitFor(() => expect(panel().querySelector('[data-rule="plan"]')!.className).toContain('ok'))
  expect(changed).toHaveBeenCalled()
  window.removeEventListener(REFRESH_EVENT, changed)
})

it('test_a_designs_or_plans_path_picks_its_role_unless_chosen_by_hand', async () => {
  stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail({ evidence: { ...READY, missing: ['design', 'plan'] } }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  const role = within(form).getByLabelText('Role') as HTMLSelectElement
  expect(role.value).toBe('design')
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/Checkout - Plan.md')
  expect(role.value).toBe('plan')
  await userEvent.clear(within(form).getByLabelText('Note path'))
  await userEvent.type(within(form).getByLabelText('Note path'), 'designs/Checkout - Design.md')
  expect(role.value).toBe('design')
  await userEvent.selectOptions(role, 'research')
  await userEvent.clear(within(form).getByLabelText('Note path'))
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/Other.md')
  expect(role.value).toBe('research')
})

it('test_link_list_offers_remove_only_on_my_links', async () => {
  const f = stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail(),
    'PUT /api/doc-links': { subject: 'DEMO-41', links: [] } })
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  const list = await within(panel()).findByRole('list', { name: 'Doc links' })
  await within(list).findByRole('button', { name: 'Remove Checkout - Design' })
  const theirs = within(list).getByText('Field notes').closest('li')!
  expect(within(theirs).queryByRole('button')).toBeNull()
  expect(theirs.textContent).toContain('added by hermes: only they can remove it')
  await userEvent.click(within(list).getByRole('button', { name: 'Remove Checkout - Design' }))
  await waitFor(() => expect(writes(f, 'PUT')).toHaveLength(1))
  expect(writes(f, 'PUT')[0].body).toEqual({ subject: 'DEMO-41', links: [] })
})

it('test_a_link_another_writer_holds_is_not_sent_and_says_so', async () => {
  const f = stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  await userEvent.selectOptions(within(form).getByLabelText('Role'), 'research')
  await userEvent.selectOptions(within(form).getByLabelText('Kind'), 'url')
  await userEvent.type(within(form).getByLabelText('URL'), THEIR_RESEARCH.ref)
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  expect((await within(panel()).findByRole('status')).textContent)
    .toBe('hermes already linked this as research: it stays theirs.')
  expect(writes(f, 'PUT')).toHaveLength(0)
})

it('test_a_put_answer_without_the_new_link_says_another_writer_holds_it', async () => {
  stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail(),
    'PUT /api/doc-links': { subject: 'DEMO-41', links: [MY_DESIGN] } })
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/P.md')
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  expect((await within(panel()).findByRole('status')).textContent)
    .toBe('Another writer already holds this link: it stays theirs.')
})

it('test_bad_refs_are_refused_before_saving', async () => {
  const f = stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/P.txt')
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  expect((await within(form).findByRole('alert')).textContent).toBe('A note path is relative, ends in .md and has no .. part.')
  await userEvent.selectOptions(within(form).getByLabelText('Kind'), 'url')
  await userEvent.clear(within(form).getByLabelText('URL'))
  await userEvent.type(within(form).getByLabelText('URL'), 'example.com/x')
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  await waitFor(() => expect(within(form).getByRole('alert').textContent).toBe('A URL starts with http:// or https://.'))
  expect(writes(f, 'PUT')).toHaveLength(0)
})

it('test_a_refused_put_says_why', async () => {
  stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail(),
    'PUT /api/doc-links': () => json({ detail: 'forbidden' }, 403) })
  render(<TaskDetail taskKey="DEMO-41" />)
  const form = await openForm()
  await userEvent.type(within(form).getByLabelText('Note path'), 'plans/P.md')
  await userEvent.click(within(form).getByRole('button', { name: 'Save link' }))
  expect((await within(form).findByRole('alert')).textContent).toBe('This sign-in cannot edit doc links.')
})

it('test_this_is_mine_sets_the_human_owner_and_undo_restores_it', async () => {
  let owner = 'coder'
  const f = stubApi({
    '/api/health': { principal: ME },
    'GET /api/tasks/DEMO-41': () => detail({ owner, evidence: owner.startsWith('human:')
      ? { ...RUNNING, missing: [], checks: RUNNING.checks.slice(0, 2), exempt: [...RUNNING.exempt, { rule: 'agent', why: 'owner_work' }] }
      : RUNNING }),
    'PATCH /api/tasks/DEMO-41': (_u: string, init?: RequestInit) => { owner = JSON.parse(String(init!.body)).owner; return {} },
  })
  const changed = vi.fn()
  window.addEventListener(REFRESH_EVENT, changed)
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  await userEvent.click(await within(panel()).findByRole('button', { name: 'This is mine' }))
  await waitFor(() => expect(writes(f, 'PATCH')).toHaveLength(1))
  expect(writes(f, 'PATCH')[0]).toEqual({ url: '/api/tasks/DEMO-41', body: { owner: 'human:owner' } })
  await waitFor(() => expect(panel().querySelector('[data-rule="agent"]')!.className).toContain('exempt'))
  expect(changed).toHaveBeenCalledTimes(1)
  expect(within(panel()).queryByRole('button', { name: 'This is mine' })).toBeNull()
  await userEvent.click(within(panel()).getByRole('button', { name: 'Undo' }))
  await waitFor(() => expect(writes(f, 'PATCH')).toHaveLength(2))
  expect(writes(f, 'PATCH')[1].body).toEqual({ owner: 'coder' })
  await within(panel()).findByRole('button', { name: 'This is mine' })
  expect(changed).toHaveBeenCalledTimes(2)
  window.removeEventListener(REFRESH_EVENT, changed)
})

it('test_this_is_mine_shows_only_when_the_agent_rule_is_missing', async () => {
  stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  await within(panel()).findByRole('button', { name: 'Add link' })
  expect(within(panel()).queryByRole('button', { name: 'This is mine' })).toBeNull()
})

const VAULT = { principal: ME, obsidian_vault: 'team-notes', obsidian_prefix: 'wiki/' }

it('test_note_links_open_in_obsidian_when_a_vault_is_set', async () => {
  const quoted = { ...MY_DESIGN, ref: "designs/Ann's Board - Design.md", title: "Ann's Board - Design" }
  stubApi({ '/api/health': VAULT, 'GET /api/tasks/DEMO-41': detail({
    docs: [quoted, THEIR_RESEARCH],
    evidence: { ...READY, checks: [{ rule: 'design', ok: true, ref: quoted.ref, from: 'task' }, { rule: 'plan', ok: false }] },
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  const list = await within(panel()).findByRole('list', { name: 'Doc links' })
  const title = await within(list).findByRole('link', { name: "Ann's Board - Design" })
  const href = 'obsidian://open?vault=team-notes&file=wiki%2Fdesigns%2FAnn%27s%20Board%20-%20Design'
  expect(title.getAttribute('href')).toBe(href)
  expect(within(list).getByText(quoted.ref).tagName).toBe('SPAN')
  const ev = within(panel()).getByRole('list', { name: 'Evidence' })
  expect(within(ev).getByRole('link', { name: `Open ${quoted.ref} in Obsidian` }).getAttribute('href')).toBe(href)
  expect(within(list).getByRole('link', { name: 'Field notes' }).getAttribute('href')).toBe(THEIR_RESEARCH.ref)
})

it('test_epic_notes_in_the_evidence_open_in_obsidian_too', async () => {
  const epicPlan = { ...MY_DESIGN, ref: 'plans/Checkout - Plan.md', role: 'plan', added_by: 'hermes' }
  stubApi({ '/api/health': VAULT, 'GET /api/tasks/DEMO-41': detail({
    epic_docs: [epicPlan], evidence: READY_DONE_FROM_EPIC,
  }) })
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  const ev = within(panel()).getByRole('list', { name: 'Evidence' })
  expect((await within(ev).findByRole('link', { name: 'Open plans/Checkout - Plan.md in Obsidian' })).getAttribute('href'))
    .toBe('obsidian://open?vault=team-notes&file=wiki%2Fplans%2FCheckout%20-%20Plan')
})

it('test_without_a_vault_note_links_stay_plain_text', async () => {
  stubApi({ '/api/health': { principal: ME }, 'GET /api/tasks/DEMO-41': detail() })
  render(<TaskDetail taskKey="DEMO-41" />)
  await loaded()
  const list = await within(panel()).findByRole('list', { name: 'Doc links' })
  await within(list).findByRole('button', { name: 'Remove Checkout - Design' })
  expect(within(list).getByText('Checkout - Design').tagName).toBe('SPAN')
  expect(document.querySelector('a[href^="obsidian:"]')).toBeNull()
})

const READY_DONE_FROM_EPIC = { ...READY, missing: [], checks: [READY.checks[0], { rule: 'plan', ok: true, ref: 'plans/Checkout - Plan.md', from: 'epic' }] }
