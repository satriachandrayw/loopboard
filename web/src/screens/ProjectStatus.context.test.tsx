import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import ProjectStatus from './ProjectStatus'
import { obsidianHref, resetNoteConfig } from '../noteLinks'
import { asContext, topicLabel } from '../projectContext'
import { clearToken } from '../token'
import { json, mockMatchMedia, mockWidth, PROJECTS, stubApi, urls } from '../test/api'

// The project page's Context panel (issue #42): the wiki hub's summary and topics, read-only, with Obsidian links.

beforeEach(() => {
  clearToken(); resetNoteConfig(); mockMatchMedia(false); localStorage.clear()
  window.location.hash = '#/status?project=DEMO'
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers(); window.location.hash = '' })

const NOW = Math.floor(Date.UTC(2026, 11, 14, 3, 0, 0) / 1000) // Monday 14 Dec, 10:00 WIB
const VAULT = { principal: 'me', obsidian_vault: 'team-notes', obsidian_prefix: 'wiki/' }
const CFG = { vault: 'team-notes', prefix: 'wiki/' }

const STATUS = {
  project: { key: 'DEMO', name: 'Demo app' }, forget_days: 7,
  headline: { moving: 0, waits_on_you: 0, forgotten: 0, top_epic: null },
  needs: [], update: [], more_moved: 0, forgotten: [], not_started: [], release: 0, parked_epics: 0,
}

const FILLED = {
  project: { key: 'DEMO', name: 'Demo app' },
  context: {
    hub: 'projects/AcmeHub.md', source: 'wiki', synced_at: NOW - 3600,
    summary: 'AcmeHub (acmehub.example): a demo photo product, run by agents.',
    topics: [
      { name: 'AcmeHub - Payments', path: 'topics/AcmeHub - Payments.md', line: 'Customers pay once, before the photo.' },
      { name: "Ann's Releases", path: 'topics/Ann\'s Releases.md', line: null },
      { name: 'AcmeHub - Missing Page', path: null, line: null },
    ],
  },
}

async function show(context: unknown, health: unknown = VAULT) {
  vi.useFakeTimers({ now: NOW * 1000, shouldAdvanceTime: true })
  const f = stubApi({ '/api/projects': PROJECTS, '/api/projects/DEMO/status': STATUS, '/api/health': health,
    '/api/projects/DEMO/context': context })
  render(<ProjectStatus />)
  await screen.findByRole('heading', { level: 1, name: 'Demo app' })
  return f
}

const panel = () => screen.findByRole('region', { name: 'Context' })

it('test_reads_the_projects_context', async () => {
  const f = await show(FILLED)
  await panel()
  expect(urls(f)).toContain('/api/projects/DEMO/context')
})

it('test_shows_the_summary_topics_hub_link_and_sync_date', async () => {
  await show(FILLED)
  const p = await panel()
  expect(within(p).getByText(FILLED.context.summary)).toBeTruthy()
  const topics = within(p).getByRole('list', { name: 'Topics' })
  const rows = within(topics).getAllByRole('listitem')
  expect(rows.map((r) => r.textContent)).toEqual([
    'PaymentsCustomers pay once, before the photo.', "Ann's Releases", 'Missing Page'])
  expect(within(p).getByText('Synced 14 Dec')).toBeTruthy()
})

it('test_topics_and_hub_open_in_obsidian_with_the_doc_link_href', async () => {
  await show(FILLED)
  const p = await panel()
  const pay = await within(p).findByRole('link', { name: 'Payments' })
  expect(pay.getAttribute('href')).toBe(obsidianHref('topics/AcmeHub - Payments.md', CFG))
  expect(pay.getAttribute('href')).toBe('obsidian://open?vault=team-notes&file=wiki%2Ftopics%2FAcmeHub%20-%20Payments')
  expect(within(p).getByRole('link', { name: "Ann's Releases" }).getAttribute('href'))
    .toBe('obsidian://open?vault=team-notes&file=wiki%2Ftopics%2FAnn%27s%20Releases')
  expect(within(p).getByRole('link', { name: 'AcmeHub hub' }).getAttribute('href'))
    .toBe('obsidian://open?vault=team-notes&file=wiki%2Fprojects%2FAcmeHub')
})

it('test_a_topic_with_no_page_is_plain_text', async () => {
  await show(FILLED)
  const p = await panel()
  await within(p).findByRole('link', { name: 'Payments' })
  expect(within(p).queryByRole('link', { name: 'Missing Page' })).toBeNull()
  expect(within(p).getByText('Missing Page').tagName).toBe('SPAN')
})

it('test_without_a_vault_note_names_stay_plain_text', async () => {
  const f = await show(FILLED, { principal: 'me' })
  const p = await panel()
  await waitFor(() => expect(urls(f)).toContain('/api/health'))
  await new Promise((r) => setTimeout(r, 20))
  expect(within(p).getByText('Payments')).toBeTruthy()
  expect(p.querySelector('a[href^="obsidian:"]')).toBeNull()
})

it('test_a_project_never_synced_shows_no_context_yet', async () => {
  await show({ project: { key: 'DEMO', name: 'Demo app' }, context: null })
  const p = await panel()
  expect(within(p).getByText('No context yet')).toBeTruthy()
  expect(within(p).queryByRole('list', { name: 'Topics' })).toBeNull()
  expect(within(p).queryByText(/Synced/)).toBeNull()
  expect(within(p).queryByRole('link')).toBeNull()
})

it('test_a_hub_without_topics_shows_no_context_yet_with_its_hub_link', async () => {
  await show({ project: { key: 'DEMO', name: 'Demo app' },
    context: { hub: 'projects/AcmeHub.md', summary: null, topics: [], source: 'wiki', synced_at: NOW } })
  const p = await panel()
  expect(within(p).getByText('No context yet')).toBeTruthy()
  expect(within(p).queryByRole('list', { name: 'Topics' })).toBeNull()
  expect(await within(p).findByRole('link', { name: 'AcmeHub hub' })).toBeTruthy()
  expect(within(p).getByText('Synced 14 Dec')).toBeTruthy()
})

it('test_a_missing_hub_shows_no_context_yet_and_no_hub_link', async () => {
  await show({ project: { key: 'DEMO', name: 'Demo app' },
    context: { hub: null, summary: null, topics: [], source: 'wiki', synced_at: NOW } })
  const p = await panel()
  expect(within(p).getByText('No context yet')).toBeTruthy()
  expect(within(p).queryByText(/hub/)).toBeNull()
  expect(within(p).getByText('Synced 14 Dec')).toBeTruthy()
})

it('test_an_older_worker_without_the_read_shows_no_panel', async () => {
  const f = await show(() => json({ detail: 'Not Found' }, 404))
  await waitFor(() => expect(urls(f)).toContain('/api/projects/DEMO/context'))
  await new Promise((r) => setTimeout(r, 20))
  expect(screen.queryByRole('region', { name: 'Context' })).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
})

it('test_context_sits_under_the_update_on_a_wide_page', async () => {
  mockWidth(1133)
  await show(FILLED)
  const p = await panel()
  const update = screen.getByRole('region', { name: 'Update' })
  expect(update.parentElement).toBe(p.parentElement)
  expect(update.compareDocumentPosition(p) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

it('test_topic_label_drops_only_the_hubs_own_prefix', () => {
  expect(topicLabel('AcmeHub - Payments', 'projects/AcmeHub.md')).toBe('Payments')
  expect(topicLabel('Other - Payments', 'projects/AcmeHub.md')).toBe('Other - Payments')
  expect(topicLabel('AcmeHub - ', 'projects/AcmeHub.md')).toBe('AcmeHub - ')
  expect(topicLabel('AcmeHub - Payments', null)).toBe('AcmeHub - Payments')
})

it('test_as_context_refuses_bodies_that_are_not_a_context', () => {
  expect(asContext([])).toBeNull()
  expect(asContext({ detail: 'Not Found' })).toBeNull()
  expect(asContext({ project: { key: 'D', name: 'D' }, context: { topics: 'x' } })).toBeNull()
  expect(asContext(FILLED)).toBe(FILLED)
})
