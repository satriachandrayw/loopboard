import { cleanup, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import NudgeBox from './NudgeBox'
import { nudgeHint } from '../nudge'
import { NUDGE, QUEUE } from '../runnerQueueCopy'
import { clearToken } from '../token'
import { json, posts, stubApi } from '../test/api'
import type { TaskMessagesResponse } from '../types'

beforeEach(() => clearToken())
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const q = (extra: Partial<TaskMessagesResponse> = {}): TaskMessagesResponse => ({
  runner: 'orca', target: 'orca:bot#3', tracked_only: false, source_url: null, review: null, can_send: true, messages: [],
  ...extra,
})
const box = (props: Partial<Parameters<typeof NudgeBox>[0]> = {}) => {
  const onSent = vi.fn(async () => {})
  render(<NudgeBox taskKey="DEMO-41" q={q()} agent="Bot" hint="Goes to Orca (orca:bot#3). Shows Delivered, then Acted."
    compact={false} onSent={onSent} onAuth={() => {}} {...props} />)
  return { onSent, panel: screen.getByRole('region', { name: 'Nudge Bot' }) }
}

it('test_send_queues_a_comment_and_clears', async () => {
  const f = stubApi({ 'POST /api/tasks/DEMO-41/messages': { id: 9 } })
  const { onSent, panel } = box()
  const text = within(panel).getByRole('textbox', { name: 'Nudge Bot' }) as HTMLTextAreaElement
  const send = within(panel).getByRole('button', { name: NUDGE.send })
  expect(send.matches(':disabled')).toBe(true) // nothing typed yet
  expect(text.placeholder).toBe(NUDGE.placeholder)
  await userEvent.type(text, '  Use the short copy on the phone.  ')
  await userEvent.click(send)
  await waitFor(() => expect(posts(f)).toEqual([
    { url: '/api/tasks/DEMO-41/messages', body: { kind: 'comment', text: 'Use the short copy on the phone.' } }]))
  await waitFor(() => expect(text.value).toBe(''))
  expect(onSent).toHaveBeenCalledTimes(1)
  expect(within(panel).getByText('Goes to Orca (orca:bot#3). Shows Delivered, then Acted.')).toBeTruthy()
})

it('test_refusal_text_shows_in_hint_place', async () => {
  for (const [detail, text] of [['nudge_off', NUDGE.off], ['no_runner', QUEUE.refused.no_runner]] as const) {
    stubApi({ 'POST /api/tasks/DEMO-41/messages': () => json({ detail }, 409) })
    const { onSent, panel } = box()
    await userEvent.type(within(panel).getByRole('textbox'), 'Check the empty case.')
    await userEvent.click(within(panel).getByRole('button', { name: NUDGE.send }))
    const alert = await within(panel).findByRole('alert')
    expect(alert.textContent).toBe(text)
    expect(alert.classList.contains('nudge-hint')).toBe(true) // in the hint's place, not under it
    expect(within(panel).queryByText(/Shows Delivered, then Acted/)).toBeNull()
    expect((within(panel).getByRole('textbox') as HTMLTextAreaElement).value).toBe('Check the empty case.') // kept
    expect(onSent).not.toHaveBeenCalled()
    cleanup()
  }
})

it('test_nudge_box_one_line_under_question_and_large_without', () => {
  stubApi({})
  const { panel } = box({ compact: true })
  const text = within(panel).getByRole('textbox') as HTMLTextAreaElement
  expect(text.rows).toBe(1)
  expect(text.placeholder).toBe('Nudge Bot…')
  cleanup()
  const large = box({ compact: false }).panel
  expect((within(large).getByRole('textbox') as HTMLTextAreaElement).rows).toBe(3)
})

it('test_tracked_only_task_shows_a_disabled_box_with_the_refusal', () => {
  stubApi({})
  const { panel } = box({ q: q({ runner: null, target: null, tracked_only: true, source_url: 'https://paperclip.test/ACME-3' }) })
  expect(within(panel).getByRole('textbox').matches(':disabled')).toBe(true)
  expect(within(panel).getByRole('button', { name: NUDGE.send }).matches(':disabled')).toBe(true)
  expect(panel.querySelector('.nudge-hint')!.textContent).toContain(QUEUE.refused.tracked_only)
  expect(within(panel).getByRole('link', { name: QUEUE.answerAt }).getAttribute('href')).toBe('https://paperclip.test/ACME-3')
})

it('test_hint_copy_follows_the_agent_state', () => {
  const qq = q()
  const orca = (category: string) => [{ source: 'orca', category }] as Parameters<typeof nudgeHint>[3]
  expect(nudgeHint({ state: 'running', agent: 'bot', at: 1 }, qq, 'Bot', orca('in_progress')))
    .toBe('Bot is working: it reads this on its next step. Shows Delivered, then Acted.')
  // Stopped to wait for the owner (its record still open): where the nudge goes, as in the mockup's state a.
  expect(nudgeHint({ state: 'not_running', agent: 'bot', at: 1 }, qq, 'Bot', orca('blocked')))
    .toBe('Goes to Orca (orca:bot#3). Shows Delivered, then Acted.')
  // Every agent record closed (state c): the runner reopens it.
  expect(nudgeHint({ state: 'not_running', agent: 'bot', at: 1 }, qq, 'Bot', orca('done')))
    .toBe('No agent is working: a nudge reopens Bot\u2019s record.')
  expect(nudgeHint(null, q({ runner: 'hermes', target: 'hermes-ask:D-4' }), 'Hermes', []))
    .toBe('Goes to Hermes (hermes-ask:D-4). Shows Delivered, then Acted.')
})

it('test_hint_follows_the_heartbeat', () => {
  const qq = q()
  const orca = (category: string) => [{ source: 'orca', category }] as Parameters<typeof nudgeHint>[3]
  expect(nudgeHint({ state: 'working', agent: 'bot', at: 1, note: null }, qq, 'Bot', orca('in_progress')))
    .toBe('Bot is working: it reads this on its next step. Shows Delivered, then Acted.')
  // Quiet: the run is open but silent, so the hint says where it goes rather than claiming the agent works.
  expect(nudgeHint({ state: 'quiet', agent: 'bot', at: 1, note: null }, qq, 'Bot', orca('in_progress')))
    .toBe('Goes to Orca (orca:bot#3). Shows Delivered, then Acted.')
  expect(nudgeHint({ state: 'not_working', agent: 'bot', at: 1, note: null }, qq, 'Bot', orca('done')))
    .toBe('No agent is working: a nudge reopens Bot\u2019s record.')
})

it('test_send_button_carries_the_send_icon', () => {
  stubApi({})
  const { panel } = box()
  expect(within(panel).getByRole('button', { name: NUDGE.send }).querySelector('svg')).toBeTruthy()
})
