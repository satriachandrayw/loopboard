import { expect, it } from 'vitest'
import { prRepos, rowLine } from './activityRow'
import { asServed } from './test/asServed'
import type { ActivityRow, TaskLink } from './types'

const ev = (kind: string, payload: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) =>
  asServed({ type: 'event', id: 1, at: 100, actor: 'github-sync-1794502819', via: 'ingest', kind, payload, ...extra }) as ActivityRow
const pr = (n: number, title = 'Store parties as rows', repo = 'acme/app') =>
  asServed({ source: 'github', title, url: `https://github.com/${repo}/pull/${n}`, external_id: `${repo}#${n}` })

it('test_connector_rows_are_short_and_untagged', () => {
  expect(rowLine(ev('item.created', {}, { item: pr(443) }))).toMatchObject({
    line: 'PR #443 opened · Store parties as rows', tag: null, wrap: false, href: 'https://github.com/acme/app/pull/443' })
  expect(rowLine(ev('item.linked', {}, { item: pr(5) })).line).toBe('PR #5 linked · Store parties as rows')
  expect(rowLine(ev('item.deployed', {}, { item: pr(5) })).line).toBe('PR #5 went live · Store parties as rows')
  expect(rowLine(ev('item.updated', { merged_at: { from: null, to: 400 } }, { item: pr(5) })).line)
    .toBe('PR #5 merged · Store parties as rows')
  expect(rowLine(ev('item.updated', { live_at: { from: null, to: 400 } }, { item: pr(5) })).line)
    .toBe('PR #5 went live · Store parties as rows')
  expect(rowLine(ev('item.updated', { status_category: { from: 'review', to: 'done' } }, { item: pr(5) })).line)
    .toBe('PR #5 · Status: review → done · Store parties as rows')
  // Other sources keep their own id; a card is a card.
  const orca = { source: 'orca', title: 'Night walk', url: null, external_id: 'bot#4' }
  expect(rowLine(ev('item.created', {}, { item: orca })).line).toBe('Orca item 4 added · Night walk')
  const card = { source: 'kanban', title: 'Fix export', url: null, external_id: 't_9' }
  expect(rowLine(ev('item.linked', {}, { item: card })).line).toBe('Card t_9 linked · Fix export')
})

// An Orca item has no web address: its rows name it in plain words, number and title (#9), never the bot's
// prefix or a dispatch id.
it('test_orca_rows_name_the_item_in_plain_words', () => {
  const item = { source: 'orca', title: 'Cards explain themselves', url: null, external_id: 'bot#108' }
  const worker = { source: 'orca', title: 'Fix the cursor refusal', url: null, external_id: 'bot#108/ctx_0123abcd' }
  expect(rowLine(ev('item.linked', {}, { item })).line).toBe('Orca item 108 linked · Cards explain themselves')
  expect(rowLine(ev('item.created', {}, { item: worker })).line).toBe('Orca item 108, worker added · Fix the cursor refusal')
  const line = (by: string, extra: Record<string, unknown>) => rowLine({
    type: 'progress', id: 1, at: 100, item_id: 3, ref: 'e1', by, kind: 'comment', text: 'Push now (D-12)',
    source: 'orca', external_id: 'bot#108', item, ...extra,
  } as ActivityRow)
  const his = line('human:owner', { ref: 'answer:e1' })
  expect(his).toMatchObject({ line: 'Push now (D-12)', tag: 'You', detail: ['Comment on Orca item 108 · Cards explain themselves'] })
  expect(his.href).toBeUndefined()
  expect(line('Helper', {}).tag).toBe('Helper')
  const report = line('coder', { kind: 'report', external_id: 'bot#108/ctx_0123abcd', item: worker })
  expect(report.detail).toEqual(['Report on Orca item 108, worker · Fix the cursor refusal'])
  // A task made from an Orca item says so in the same words; other origins read as before.
  expect(rowLine(ev('task.created', { origin: 'orca:bot#108' })).line).toBe('Task created · From Orca item 108')
  expect(rowLine(ev('task.created', { origin: 'kanban:t_9' })).line).toBe('Task created · From kanban:t_9')
  // An id of another shape is kept as it is.
  expect(rowLine(ev('item.created', {}, { item: { ...item, external_id: 'odd-id' } })).line).toBe('Orca odd-id added · Cards explain themselves')
})

it('test_repo_named_only_when_prs_span_repos', () => {
  expect(rowLine(ev('item.created', {}, { item: pr(443) }), { repos: 2 }).line).toBe('PR acme/app#443 opened · Store parties as rows')
  const links = [
    { kind: 'change', external_id: 'acme/app#1' }, { kind: 'change', external_id: 'acme/app#2' },
    { source: 'orca', external_id: 'bot#4' },
  ] as unknown as TaskLink[]
  expect(prRepos(links)).toBe(1)
  expect(prRepos([...links, { kind: 'change', external_id: 'acme/api#3' } as TaskLink])).toBe(2)
})

it('test_tag_only_for_a_person_or_an_agent', () => {
  expect(rowLine(ev('task.created', {}, { actor: 'owner@example.com' })).tag).toBe('You')
  expect(rowLine(ev('task.created', {}, { actor: 'human:owner' })).tag).toBe('You')
  expect(rowLine(ev('task.message_acted', { reply: 'Fixed in #9.' }, { actor: 'agent:bot' })).tag).toBe('Bot')
  for (const actor of ['github-sync-1794502819', 'cron', 'hermes', 'ui-rw', 'source:CI']) {
    expect(rowLine(ev('task.created', {}, { actor })).tag).toBeNull()
  }
})

it('test_task_rows_one_line_with_detail', () => {
  const r = rowLine(ev('task.updated', { waiting_on: { from: 'human:owner', to: 'agent:bot' }, status: { from: 'todo', to: 'review' } }))
  expect(r.line).toBe('Waiting on: you → Bot · Status: todo → review')
  expect(rowLine(ev('task.created')).line).toBe('Task created')
  const long = 'word '.repeat(80).trim()
  const g = rowLine(ev('task.updated', { goal: { from: null, to: long } }))
  expect(g.line).toBe(`Goal: changed · ${long}`)
  expect(g.wrap).toBe(false)
  expect(g.detail).toEqual([long])
})

it('test_written_text_is_one_line_clamped_with_detail', () => {
  const text = 'Please retry the night walk at 20 per job and tell me when the first court is done.'
  const r = rowLine(ev('task.message_queued', { kind: 'send_back', runner: 'orca', message: 2 },
    { actor: 'owner@example.com', message: { kind: 'send_back', text } }))
  expect(r.tag).toBe('You')
  expect(r.line.endsWith(` · ${text}`)).toBe(true)
  expect(r.wrap).toBe(false)
  expect(r.detail).toContain(text)
  expect(rowLine(ev('task.message_acted', { reply: 'Fixed in #9.' }, { actor: 'agent:bot' })).line).toBe('Agent replied · Fixed in #9.')
})

const dec = (extra: Record<string, unknown>) => ({
  type: 'decision', at: 100, id: 4, reply_code: 'D-12', question: 'Ship on Friday?', status: 'answered', answer: 'Yes, ship it.',
  answered_by: 'owner@example.com', answered_via: 'loopboard', answered_at: 100, task_key: 'DEMO-1', options: [], pick: null,
  target: null, outcome_evidence: null, ...extra,
}) as unknown as ActivityRow

it('test_an_answer_he_gave_is_never_cut', () => {
  const r = rowLine(dec({}))
  expect(r).toMatchObject({ line: 'D-12 answered · Yes, ship it.', tag: 'You', wrap: true })
  expect(r.detail).toEqual(['Question: Ship on Friday?'])
  // The asks ingest stores no name, only the channel: still his answer.
  expect(rowLine(dec({ answered_by: null, answered_via: 'telegram' })).tag).toBe('You')
  const open = rowLine(dec({ status: 'open', answer: null, answered_by: null, answered_via: null }))
  expect(open).toMatchObject({ line: 'D-12 asked · Ship on Friday?', tag: null, wrap: false })
})

// ---- The nudge (slice 3): a `comment` message is three one-line rows ----

const nudge = (kind: string, payload: Record<string, unknown>, msg: Record<string, unknown> = {}, actor = 'owner@example.com') =>
  ev(kind, payload, { actor, via: 'api', message: { kind: 'comment', text: 'Use the short copy on the phone.', runner: 'orca',
    delivered_at: null, acted_at: null, reply: null, ...msg } })

it('test_comment_row_shows_delivered_acted_and_reply', () => {
  const sent = nudge('task.message_queued', { kind: 'comment', message: 9, runner: 'orca', target: 'orca:bot#3' },
    { delivered_at: 200, acted_at: 300, reply: 'Done: the phone copy is short now.' })
  // The nudge: a You row, its text on one line; opened, where it went and how far it got.
  expect(rowLine(sent, { agent: 'Bot' })).toMatchObject({ line: 'Nudge · Use the short copy on the phone.', tag: 'You', wrap: false })
  expect(rowLine(sent, { agent: 'Bot' }).detail).toEqual(['Use the short copy on the phone.', 'Goes to Orca'])
  // Until the agent acted, the opened row says what it waits for.
  const waiting = nudge('task.message_queued', { kind: 'comment', message: 9, runner: 'orca', target: 'orca:bot#3' })
  expect(rowLine(waiting, { agent: 'Bot' }).detail[2]).toBe('Waiting to be delivered')
  const delivered0 = nudge('task.message_queued', { kind: 'comment', message: 9, runner: 'orca', target: 'orca:bot#3' },
    { delivered_at: 200 })
  expect(rowLine(delivered0, { agent: 'Bot' }).detail[2]).toBe('Delivered, waiting for Bot to act')
  // A runner token wrote the ack rows; delivered is a system row, acted is the agent's row with its reply.
  const delivered = nudge('task.message_delivered', { message: 9, evidence: 'turn queued in its chat' }, {}, 'orca-runner')
  expect(rowLine(delivered, { agent: 'Bot' })).toMatchObject({ line: 'Delivered to Bot · turn queued in its chat', tag: null, wrap: false })
  expect(rowLine(delivered, { agent: 'Bot' }).detail).toEqual(['Nudge: Use the short copy on the phone.'])
  const acted = nudge('task.message_acted', { message: 9, evidence: 'replied', reply: 'Done: the phone copy is short now.' },
    {}, 'orca-runner')
  expect(rowLine(acted, { agent: 'Bot' })).toMatchObject({ line: 'Acted · Done: the phone copy is short now.', tag: 'Bot', wrap: false })
  expect(rowLine(acted, { agent: 'Bot' }).detail).toEqual(['Done: the phone copy is short now.', 'Nudge: Use the short copy on the phone.'])
  // Without a reply it says how it acted; without an agent name the runner names it.
  const quiet = nudge('task.message_acted', { message: 9, evidence: 'item reopened' }, {}, 'orca-runner')
  expect(rowLine(quiet)).toMatchObject({ line: 'Acted · item reopened', tag: 'Orca' })
  expect(rowLine(delivered).line).toBe('Delivered to Orca · turn queued in its chat')
})

it('test_other_message_rows_read_as_before', () => {
  const back = ev('task.message_queued', { kind: 'send_back', message: 3, runner: 'orca' },
    { actor: 'owner@example.com', message: { kind: 'send_back', text: 'Redo it' } })
  expect(rowLine(back, { agent: 'Bot' })).toEqual(rowLine(back))
  expect(rowLine(back).line).toBe('Sent back (Orca) · Redo it')
  const acted = ev('task.message_acted', { message: 3, evidence: 'item reopened' },
    { actor: 'orca-runner', message: { kind: 'send_back', text: 'Redo it' } })
  expect(rowLine(acted, { agent: 'Bot' })).toEqual(rowLine(acted))
})

const REWRITE = {
  goal: { from: null, to: 'Exports clean up after themselves.' },
  description: { from: 'Old words about the export.', to: 'New words.' },
  done_when: { from: 'old done when', to: '- One folder left.\nCheck: run the export test.' },
  text_from_source: { from: 1, to: 0 },
  via_script: 'rewrite_text',
}

it('test_a_rewrite_row_keeps_the_original_text_one_tap_away', () => {
  const r = rowLine(ev('task.updated', REWRITE, { actor: 'hermes', via: 'api' }))
  expect(r.line).toBe('Text rewritten · original kept')
  expect(r.detail).toEqual([
    'Original goal: none', 'Original description: Old words about the export.', 'Original done when: old done when',
    'It no longer follows its source.',
  ])
  expect(r.tag).toBeNull()
})

it('test_an_undone_rewrite_says_the_original_text_is_back', () => {
  const back = Object.fromEntries(Object.entries(REWRITE).map(([k, v]) =>
    [k, typeof v === 'object' ? { from: v.to, to: v.from } : 'rewrite_text undo']))
  const r = rowLine(ev('task.updated', back, { actor: 'hermes', via: 'api' }))
  expect(r.line).toBe('Rewrite undone · original text back')
  expect(r.detail).toEqual([
    'Removed rewrite of the goal: Exports clean up after themselves.', 'Removed rewrite of the description: New words.',
    'Removed rewrite of the done when: - One folder left.\nCheck: run the export test.', 'It follows its source again.',
  ])
})

it('test_a_person_edit_still_reads_as_before', () => {
  const r = rowLine(ev('task.updated', { description: { from: 'a', to: 'b' } }, { actor: 'owner@example.com' }))
  expect(r.line).toBe('Description: changed · b')
})

// A merged PR with nothing to release (#46): its row says merged, and why the task is finished.
it('test_a_docs_only_merge_says_why_nothing_waits', () => {
  const p = { merged_at: { from: null, to: 400 }, live_at: { from: null, to: 400 }, change_scope: { from: null, to: 'docs' },
    raw_status: { from: 'open', to: 'merged' } }
  expect(rowLine(ev('item.updated', p, { item: pr(5) }))).toMatchObject({
    line: 'PR #5 merged · Store parties as rows',
    detail: ['Source status: open → merged', 'Done: it only changes docs, so nothing waits for a release'] })
  const tests = { live_at: { from: null, to: 400 }, change_scope: { from: null, to: 'tests' } }
  expect(rowLine(ev('item.updated', tests, { item: pr(5) })).detail)
    .toEqual(['Done: it only changes tests, so nothing waits for a release'])
  // first seen already merged: the new PR's row says why too; an open one with a scope says nothing
  const created = { merged_at: 400, live_at: 400, change_scope: 'docs_tests', status_category: 'review' }
  expect(rowLine(ev('item.created', created, { item: pr(5) })).detail)
    .toContain('Done: it only changes docs and tests, so nothing waits for a release')
  expect(rowLine(ev('item.created', { change_scope: 'docs' }, { item: pr(5) })).detail ?? [])
    .not.toContain('Done: it only changes docs, so nothing waits for a release')
  // a PR that touches code still goes live the usual way, and says nothing about its scope
  const code = { live_at: { from: null, to: 400 }, change_scope: 'code' }
  expect(rowLine(ev('item.updated', code, { item: pr(5) })).line).toBe('PR #5 went live · Store parties as rows')
})

it('test_a_paperclip_card_shows_no_internal_code', () => {
  const at = { source: 'paperclip', ref: 'OPS-1', url: null }
  expect(rowLine(dec({ reply_code: 'pc:0a1b2c3d', status: 'open', answer: null, question: 'Merge it?', answer_at: at }) as never).line)
    .toBe('Paperclip OPS-1 asked · Merge it?')
})
